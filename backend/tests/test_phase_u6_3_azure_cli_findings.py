"""U6.3: acceptance tests for the findings of the independent Azure CLI verification (2026-12-04).

Covers: subscription lifecycle (Disabled/Enabled/historical), inventory reconciliation by resource id,
Cost Management HTTP 429 handling (throttled state, Retry-After, backoff+jitter, de-duplication, preserved
evidence, no zero/empty conversion) and "no eligible AI resources". Mock transport only: no Azure call.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from cloud_recommender.core.config import Settings
from cloud_recommender.schemas.azure_live import DataAccessState
from cloud_recommender.schemas.common import CloudProvider
from cloud_recommender.schemas.monitoring import MonitoringQueryRequest
from cloud_recommender.services.azure_live.data_service import AzureLiveDataService
from cloud_recommender.services.azure_live.lifecycle import classify_subscription_state
from cloud_recommender.services.azure_live.throttle_guard import (
    MAX_COOLDOWN_SECONDS,
    MIN_COOLDOWN_SECONDS,
    CostQueryThrottleGuard,
    get_cost_throttle_guard,
)
from cloud_recommender.services.inventory.inventory_reconciliation import reconcile_inventories
from cloud_recommender.services.monitoring.monitoring_service import CentralizedMonitoringService

ENABLED = "9636348b-8445-4441-94d2-f6191f131721"  # Microsoft Azure India (Enabled)
DISABLED = "f718c261-ab85-49fd-907e-99c022cc2aeb"  # Azure subscription 1 (Disabled)


# ----------------------------------------------------------------------------- lifecycle
def test_disabled_subscription_is_not_active_and_blocks_live_operations_but_keeps_history() -> None:
    lc = classify_subscription_state("Disabled")
    assert lc.label == "Disabled" and lc.is_active is False
    assert not lc.supports_live_discovery and not lc.supports_financial_sync
    assert lc.historical_evidence_available is True


def test_enabled_subscription_supports_everything() -> None:
    lc = classify_subscription_state("Enabled")
    assert lc.is_active and lc.supports_live_discovery and lc.supports_financial_sync


def test_unknown_state_is_never_assumed_enabled_and_warned_blocks_financial_sync() -> None:
    assert classify_subscription_state(None).is_active is False
    assert classify_subscription_state("").supports_live_discovery is False
    warned = classify_subscription_state("Warned")
    assert warned.supports_live_discovery and not warned.supports_financial_sync


# ----------------------------------------------------------------------------- reconciliation
def test_resource_count_discrepancy_is_reported_not_forced() -> None:
    cli = [f"/subscriptions/{ENABLED}/resourceGroups/rg/providers/T/r{i}" for i in range(21)]
    app = cli[:20]  # the app lists 20 of the CLI's 21
    r = reconcile_inventories(cli, app)
    assert (r.cli_count, r.app_count) == (21, 20)
    assert r.missing_from_app == [cli[20].lower()] and r.additional_in_app == []
    assert r.explained is False and "unexplained-missing" in r.summary


def test_scope_based_exclusion_explains_the_difference_and_matching_is_case_insensitive() -> None:
    cli = [
        "/subscriptions/S/resourceGroups/RG-A/providers/Microsoft.Web/sites/FinopsBackendApp",
        "/subscriptions/S/resourceGroups/rg-b/providers/x/y",
    ]
    app = ["/subscriptions/s/resourcegroups/rg-b/providers/X/Y"]
    r = reconcile_inventories(
        cli, app, {cli[0]: "resource group rg-a is outside the configured scope"}
    )
    assert r.explained is True and len(r.matched) == 1
    assert list(r.excluded.values()) == ["resource group rg-a is outside the configured scope"]


def test_additional_app_resources_and_duplicates_are_listed() -> None:
    r = reconcile_inventories(["/a/1", "/a/1", "/a/2"], ["/a/2", "/a/3", "/a/3"])
    assert (
        r.additional_in_app == ["/a/3"]
        and r.duplicate_cli_ids == ["/a/1"]
        and r.duplicate_app_ids == ["/a/3"]
    )


# ----------------------------------------------------------------------------- throttle guard
class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_429_starts_a_cooldown_honouring_retry_after_with_bounded_backoff_and_jitter() -> None:
    clock = Clock()
    g = CostQueryThrottleGuard(clock=clock, jitter=lambda: 0.0)
    first = g.record_throttled("k", None)
    assert first == MIN_COOLDOWN_SECONDS  # default floor
    second = g.record_throttled("k", None)
    assert second == MIN_COOLDOWN_SECONDS * 2  # exponential backoff on repeated 429
    assert g.record_throttled("k2", 120) == 120  # Retry-After longer than the floor is honoured
    for _ in range(12):
        g.record_throttled("k3", None)
    assert g.record_throttled("k3", None) <= MAX_COOLDOWN_SECONDS  # bounded
    jittered = CostQueryThrottleGuard(clock=clock, jitter=lambda: 1.0).record_throttled("j", 100)
    assert 100 < jittered <= 125  # jitter only extends, never shortens, the wait
    assert g.status("k").throttled is True
    clock.t += 10_000
    assert g.status("k").throttled is False


@pytest.mark.asyncio
async def test_identical_concurrent_requests_make_one_call_and_cooldown_prevents_retry_storms() -> (
    None
):
    g = CostQueryThrottleGuard()
    calls = 0

    async def call() -> str:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return "v"

    out = await asyncio.gather(*[g.run("k", call) for _ in range(5)])
    assert calls == 1 and sorted(o for o, _ in out) == [
        "ok",
        "shared",
        "shared",
        "shared",
        "shared",
    ]
    g.record_throttled("k", 60)
    outcome, status = await g.run("k", call)
    assert (
        outcome == "cooldown" and status.throttled and calls == 1
    )  # no network call while cooling down


def _service(
    _monkeypatch: pytest.MonkeyPatch, handler: Any
) -> tuple[AzureLiveDataService, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    async def rec(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        await asyncio.sleep(
            0.02
        )  # a real network call yields; this is what lets identical callers overlap
        return handler(request)  # type: ignore[no-any-return]

    session = SimpleNamespace(
        connection_id=f"conn-{id(handler)}",
        owner_key="o",
        tenant_id="t",
        client_id="c",
        token=SimpleNamespace(value="tok"),
    )
    svc = AzureLiveDataService(session, Settings(), transport=httpx.MockTransport(rec))  # type: ignore[arg-type]
    get_cost_throttle_guard()._entries.clear()
    return svc, seen


COST_OK = {
    "properties": {
        "columns": [{"name": "PreTaxCost"}, {"name": "ServiceName"}, {"name": "Currency"}],
        "rows": [[12.5, "Azure OpenAI", "USD"], [3.0, "Storage", "USD"]],
    }
}


@pytest.mark.asyncio
async def test_http_429_is_throttled_not_empty_not_zero_and_sends_no_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc, seen = _service(
        monkeypatch,
        lambda _r: httpx.Response(
            429, headers={"Retry-After": "90"}, json={"error": {"code": "TooManyRequests"}}
        ),
    )
    d = await svc.cost(ENABLED, "month_to_date")
    assert d.state == DataAccessState.THROTTLED and d.http_status == 429
    assert d.items is None and d.count is None  # NOT [] (that would read as "no spend")
    assert "not zero" in (d.message or "") and (d.retry_after_seconds or 0) >= 90
    assert len(seen) == 1  # exactly one attempt: no retry storm
    again = await svc.cost(ENABLED, "month_to_date")
    assert (
        again.state == DataAccessState.THROTTLED and len(seen) == 1
    )  # cooldown: no new request at all


@pytest.mark.asyncio
async def test_throttling_preserves_the_last_valid_financial_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        state["n"] += 1
        return (
            httpx.Response(200, json=COST_OK)
            if state["n"] == 1
            else httpx.Response(429, headers={"Retry-After": "30"}, json={})
        )

    svc, _ = _service(monkeypatch, handler)
    ok = await svc.cost(ENABLED, "month_to_date")
    assert ok.state == DataAccessState.ACCESSIBLE and ok.items[0]["total"] == 15.5  # type: ignore[index]
    get_cost_throttle_guard()._entries[
        next(iter(get_cost_throttle_guard()._entries))
    ].cooldown_until = 0.0
    throttled = await svc.cost(ENABLED, "month_to_date")
    assert throttled.state == DataAccessState.THROTTLED and throttled.stale is True
    assert (
        throttled.items and throttled.items[0]["total"] == 15.5
    )  # valid evidence kept, clearly marked stale
    assert throttled.last_success_at is not None and "last successful result" in (
        throttled.message or ""
    )


@pytest.mark.asyncio
async def test_simultaneous_identical_cost_requests_share_one_network_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc, seen = _service(monkeypatch, lambda _r: httpx.Response(200, json=COST_OK))
    results = await asyncio.gather(*[svc.cost(ENABLED, "month_to_date") for _ in range(4)])
    assert len(seen) == 1 and all(r.state == DataAccessState.ACCESSIBLE for r in results)


@pytest.mark.asyncio
async def test_throttle_state_is_scoped_per_subscription(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return (
            httpx.Response(429, json={})
            if ENABLED in request.url.path
            else httpx.Response(200, json=COST_OK)
        )

    svc, _ = _service(monkeypatch, handler)
    assert (await svc.cost(ENABLED, "month_to_date")).state == DataAccessState.THROTTLED
    assert (
        await svc.cost(DISABLED, "month_to_date")
    ).state == DataAccessState.ACCESSIBLE  # other scope unaffected


# ----------------------------------------------------------------------------- no eligible AI resources
@pytest.mark.asyncio
async def test_no_eligible_ai_resources_is_not_instrumentation_required_and_no_metric_query_is_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[httpx.Request] = []
    real = httpx.AsyncClient

    def factory(*a: Any, **k: Any) -> httpx.AsyncClient:
        k["transport"] = httpx.MockTransport(
            lambda r: (sent.append(r), httpx.Response(200, json={}))[1]  # type: ignore[func-returns-value]
        )
        return real(*a, **k)

    monkeypatch.setattr(httpx, "AsyncClient", factory)

    class FakeAzure:
        async def analyze_subscription(self, **_: Any) -> Any:
            return SimpleNamespace(resources=[], scope_name="Microsoft Azure India")

        async def get_access_token(self) -> tuple[str, None]:
            return "tok", None

    svc = CentralizedMonitoringService(
        settings=Settings(allow_demo_fixtures=False),
        azure_service=FakeAzure(),  # type: ignore[arg-type]
    )
    out = await svc.get_token_economics(
        MonitoringQueryRequest(
            provider=CloudProvider.AZURE, scope_id=ENABLED, time_window="90d", interval="1d"
        )
    )
    assert out.data_status == "no_eligible_resources"
    assert out.discovered_ai_resources_count == 0
    assert "instrumentation" not in out.status_message.lower()
    assert "not evidence of zero" in out.status_message
    assert sent == []  # no Azure Monitor query without a valid authorized resource id
