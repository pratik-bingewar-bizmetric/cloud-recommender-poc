"""Phase U6.3: Azure token telemetry status handling (mock transport only; no Azure call is made).

Regression for the defect where every non-403 failure (400 unsupported metric names, 429, 5xx, transport
errors) was reported as "Azure Monitor returned HTTP 200 ... zero datapoints", and where unverified metric
names were sent in one request.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from cloud_recommender.core.config import Settings
from cloud_recommender.schemas.common import CloudProvider, ServiceCategory
from cloud_recommender.schemas.inventory import DiscoveredResource
from cloud_recommender.schemas.monitoring import MonitoringQueryRequest
from cloud_recommender.services.monitoring.monitoring_service import CentralizedMonitoringService

_REAL_CLIENT = httpx.AsyncClient  # captured before any monkeypatch so patches never nest
SUB = "9636348b-8445-4441-94d2-f6bf4e3b6bd0"
RID = f"/subscriptions/{SUB}/resourceGroups/rg-ai/providers/Microsoft.CognitiveServices/accounts/aoai-1"


def _service(
    monkeypatch: pytest.MonkeyPatch, handler: Any
) -> tuple[CentralizedMonitoringService, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)  # type: ignore[no-any-return]

    def factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(recording)
        return _REAL_CLIENT(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)
    res = DiscoveredResource(
        provider=CloudProvider.AZURE,
        resource_id=RID,
        resource_name="aoai-1",
        native_resource_type="Microsoft.CognitiveServices/accounts",
        canonical_service_id="azure-openai",
        service_category=ServiceCategory.AI_ML,
        region="eastus",
        parent_scope_id="rg-ai",
        subscription_id=SUB,
        resource_group="rg-ai",
    )

    class FakeAzure:
        async def analyze_subscription(self, **_: Any) -> Any:
            return SimpleNamespace(resources=[res], scope_name="Microsoft Azure India")

        async def get_access_token(self) -> tuple[str, None]:
            return "token", None

    svc = CentralizedMonitoringService(
        settings=Settings(allow_demo_fixtures=False),
        azure_service=FakeAzure(),  # type: ignore[arg-type]
    )
    return svc, seen


def _req() -> MonitoringQueryRequest:
    return MonitoringQueryRequest(
        provider=CloudProvider.AZURE, scope_id=SUB, time_window="90d", interval="1d"
    )


def _definitions(names: list[str]) -> httpx.Response:
    return httpx.Response(200, json={"value": [{"name": {"value": n}} for n in names]})


@pytest.mark.asyncio
async def test_metric_400_is_a_provider_error_not_http_200_no_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/metricDefinitions"):
            return _definitions(["ProcessedPromptTokens", "GeneratedTokens"])
        return httpx.Response(400, json={"error": {"code": "BadRequest"}})

    svc, _ = _service(monkeypatch, handler)
    out = await svc.get_token_economics(_req())
    assert out.data_status == "provider_error"
    assert "HTTP 200" not in out.status_message and "HTTP 400" in out.status_message


@pytest.mark.asyncio
async def test_resource_without_token_metrics_is_unsupported_not_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/metricDefinitions"), (
            "no metric query may be sent for unsupported resources"
        )
        return _definitions(["SomeOtherMetric"])

    svc, seen = _service(monkeypatch, handler)
    out = await svc.get_token_economics(_req())
    assert out.data_status == "unsupported_metrics"
    assert len(seen) == 1


@pytest.mark.asyncio
async def test_only_supported_metric_names_are_requested(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/metricDefinitions"):
            return _definitions(
                ["ProcessedPromptTokens", "GeneratedTokens", "TokenTransaction", "Latency"]
            )
        return httpx.Response(
            200,
            json={
                "value": [
                    {
                        "name": {"value": "ProcessedPromptTokens"},
                        "timeseries": [
                            {"data": [{"timeStamp": "2026-12-01T00:00:00Z", "total": 100}]}
                        ],
                    },
                    {
                        "name": {"value": "GeneratedTokens"},
                        "timeseries": [
                            {"data": [{"timeStamp": "2026-12-01T00:00:00Z", "total": 40}]}
                        ],
                    },
                    {
                        "name": {"value": "TokenTransaction"},
                        "timeseries": [
                            {"data": [{"timeStamp": "2026-12-01T00:00:00Z", "total": 140}]}
                        ],
                    },
                ]
            },
        )

    svc, seen = _service(monkeypatch, handler)
    out = await svc.get_token_economics(_req())
    metric_calls = [r for r in seen if r.url.path.endswith("/metrics")]
    assert len(metric_calls) == 1
    names = metric_calls[0].url.params["metricnames"].split(",")
    assert names == ["ProcessedPromptTokens", "GeneratedTokens", "TokenTransaction"]
    assert "InputTokens" not in names  # never requested when the definitions do not list it
    assert out.data_status == "live_telemetry"
    # total is not prompt + completion + transaction (no double counting)
    assert out.total_tokens == 140 and out.prompt_tokens == 100 and out.completion_tokens == 40


@pytest.mark.asyncio
async def test_http_200_without_datapoints_states_the_granularity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/metricDefinitions"):
            return _definitions(["TokenTransaction"])
        return httpx.Response(
            200, json={"value": [{"name": {"value": "TokenTransaction"}, "timeseries": []}]}
        )

    svc, _ = _service(monkeypatch, handler)
    out = await svc.get_token_economics(_req())
    assert out.data_status == "no_data_available"
    assert "HTTP 200" in out.status_message and "granularity P1D" in out.status_message


@pytest.mark.asyncio
async def test_all_403_is_permission_required_and_transport_error_is_provider_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc, _ = _service(monkeypatch, lambda _r: httpx.Response(403, json={}))
    assert (await svc.get_token_economics(_req())).data_status == "unavailable_permission_required"

    def boom(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    svc2, _ = _service(monkeypatch, boom)
    out = await svc2.get_token_economics(_req())
    assert out.data_status == "provider_error" and "definitions_transport" in out.status_message
