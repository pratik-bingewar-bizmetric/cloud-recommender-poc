"""Phase 05.8-H.1 Decision 2: deterministic token pricing policy.

All rates below are SYNTHETIC test values from an explicitly injected, versioned fixture catalog. They
are not provider prices and are never used by production code (the default provider resolves nothing).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import pytest

from cloud_recommender.core.config import Settings
from cloud_recommender.schemas.common import CloudProvider, ServiceCategory
from cloud_recommender.schemas.inventory import DiscoveredResource, SubscriptionOrProjectAnalysis
from cloud_recommender.schemas.monitoring import MonitoringQueryRequest
from cloud_recommender.schemas.recommendation import CostBreakdown
from cloud_recommender.services.inventory.azure_inventory import AzureInventoryService
from cloud_recommender.services.inventory.gcp_inventory import GcpInventoryService
from cloud_recommender.services.monitoring.monitoring_service import CentralizedMonitoringService
from cloud_recommender.services.monitoring.token_pricing import (
    UNAVAILABLE_TOKEN_PRICING,
    TokenPricingCatalog,
    TokenRate,
    TokenUsageLine,
    present,
    price_token_usage,
)

SYNTHETIC_VERSION = "synthetic-fixture-2026-12-17.v1"
_SYN = "SYNTHETIC test rate (not a provider price)"
USD_RATE = TokenRate(
    currency="USD",
    prompt_rate_per_million=Decimal("2.5"),
    completion_rate_per_million=Decimal("10"),
    source=_SYN,
)
EUR_RATE = TokenRate(
    currency="EUR",
    prompt_rate_per_million=Decimal("2.5"),
    completion_rate_per_million=Decimal("10"),
    source=_SYN,
)
FREE_RATE = TokenRate(currency="USD", free=True, source="SYNTHETIC confirmed free tier")

# resource name -> (prompt, completion, total)
USAGE = {"res-a": (2193, 8623, 10816), "res-b": (1945, 752, 2697)}


def _catalog(rates: dict[str, TokenRate]) -> TokenPricingCatalog:
    return TokenPricingCatalog(
        version_id=SYNTHETIC_VERSION, source="synthetic test fixture", rates=rates
    )


def _resource(name: str) -> DiscoveredResource:
    return DiscoveredResource(
        provider=CloudProvider.AZURE,
        resource_id=f"/subscriptions/sub-1/resourceGroups/rg-{name}/providers/Microsoft.CognitiveServices/accounts/{name}",
        resource_name=name,
        resource_group=f"rg-{name}",
        native_resource_type="Microsoft.CognitiveServices/accounts",
        canonical_service_id="azure-openai",
        service_category=ServiceCategory.AI_ML,
        region="eastus",
        parent_scope_id="sub-1",
        subscription_id="sub-1",
        tags_or_labels={},
        configuration={},
        relationships=[],
        origin="discovered",
        pricing_status="verified",
        estimated_monthly_cost=Decimal("0.00"),
        calculation_explanation="",
        discovery_timestamp=datetime.now(UTC),
    )


def _metric(name: str, value: int, ts: str = "2026-10-21T09:00:00Z") -> dict[str, Any]:
    return {
        "name": {"value": name},
        "timeseries": [{"data": [{"timeStamp": ts, "total": float(value)}]}],
    }


async def _run(
    monkeypatch: pytest.MonkeyPatch, pricing: Any, usage: dict[str, tuple[int, int, int]] = USAGE
) -> Any:
    settings = Settings(_env_file=None, offline_pricing_mode=True)  # type: ignore[call-arg]
    az = AzureInventoryService(settings=settings)
    svc = CentralizedMonitoringService(
        settings=settings,
        azure_service=az,
        gcp_service=GcpInventoryService(settings=settings),
        token_pricing=pricing,
    )
    analysis = SubscriptionOrProjectAnalysis(
        provider=CloudProvider.AZURE,
        scope_id="sub-1",
        scope_name="Synthetic Sub",
        scope_type="azure_subscription",
        resource_count=len(usage),
        resources=[_resource(n) for n in usage],
        data_source="live_authenticated",
        cost_breakdown=CostBreakdown(
            subtotal=Decimal("0"), total_monthly=Decimal("0"), total_annual=Decimal("0")
        ),
        architecture_mermaid="",
    )
    monkeypatch.setattr(az, "analyze_subscription", AsyncMock(return_value=analysis))
    monkeypatch.setattr(az, "get_access_token", AsyncMock(return_value=("t", "azure_cli")))

    class Resp:
        def __init__(self, data: dict[str, Any]) -> None:
            self.status_code = 200
            self._data = data

        def json(self) -> dict[str, Any]:
            return self._data

    class Client:
        async def __aenter__(self) -> Client:
            return self

        async def __aexit__(self, *_a: Any) -> None:
            return None

        async def get(self, url: str, *_a: Any, **_k: Any) -> Resp:
            if url.endswith("/metricDefinitions"):
                return Resp(
                    {
                        "value": [
                            {"name": {"value": n}}
                            for n in (
                                "ProcessedPromptTokens",
                                "GeneratedTokens",
                                "TokenTransaction",
                            )
                        ]
                    }
                )
            for name, (p, c, t) in usage.items():
                if f"/accounts/{name}/" in url:
                    return Resp(
                        {
                            "value": [
                                _metric("ProcessedPromptTokens", p),
                                _metric("GeneratedTokens", c),
                                _metric("TokenTransaction", t),
                            ]
                        }
                    )
            raise AssertionError(f"unexpected url {url}")

    import httpx

    monkeypatch.setattr(httpx, "AsyncClient", lambda **_kw: Client())
    return await svc.get_token_economics(
        MonitoringQueryRequest(provider=CloudProvider.AZURE, scope_id="sub-1", time_window="7d")
    )


# ---------------------------------------------------------------- pure policy


def test_default_provider_has_no_prices() -> None:
    assert UNAVAILABLE_TOKEN_PRICING.version_id is None
    assert (
        UNAVAILABLE_TOKEN_PRICING.resolve(
            provider="azure", resource_id="x", resource_name="gpt-4o", model_id="gpt-4o"
        )
        is None
    )


def test_round_half_up_only_at_presentation() -> None:
    cov = price_token_usage(
        [TokenUsageLine("a", 50, 0, 50, TokenRate("USD", Decimal("1"), Decimal("1")))],
        catalog_version=SYNTHETIC_VERSION,
    )
    # 50 tokens * $1 / 1M = 0.00005 exactly (raw, unrounded); HALF_UP presents 0.0001 (HALF_EVEN would be 0.0000)
    assert cov.total() == Decimal("0.00005")
    assert present(cov.total()) == Decimal("0.0001")


def test_unknown_price_and_unknown_quantity_are_null_free_is_zero() -> None:
    cov = price_token_usage(
        [
            TokenUsageLine("unpriced", 10, 10, 20, None),
            TokenUsageLine("no-split", 0, 0, 500, USD_RATE),  # total only: split unknown
            TokenUsageLine("free", 0, 0, 900, FREE_RATE),
        ],
        catalog_version=SYNTHETIC_VERSION,
    )
    by_key = {pl.key: pl for pl in cov.lines}
    assert by_key["unpriced"].status == "unpriced" and by_key["unpriced"].cost is None
    assert by_key["no-split"].status == "unknown_quantity" and by_key["no-split"].cost is None
    assert by_key["free"].status == "free" and by_key["free"].cost == Decimal("0")
    assert cov.status == "partial"
    assert cov.total() is None
    assert cov.free_tokens == 900 and cov.unpriced_tokens == 520 and cov.unknown_quantity_lines == 1


def test_missing_component_rate_is_unpriced_but_zero_quantity_needs_no_rate() -> None:
    prompt_only = TokenRate("USD", prompt_rate_per_million=Decimal("2"))
    cov = price_token_usage(
        [
            TokenUsageLine("ok", 1000, 0, 1000, prompt_only),
            TokenUsageLine("missing", 1000, 5, 1005, prompt_only),
        ],
        catalog_version=SYNTHETIC_VERSION,
    )
    by_key = {pl.key: pl for pl in cov.lines}
    assert by_key["ok"].cost == Decimal("0.002")
    assert by_key["missing"].status == "unpriced" and by_key["missing"].cost is None


def test_mixed_currency_totals_kept_separate() -> None:
    cov = price_token_usage(
        [
            TokenUsageLine("a", 1000, 0, 1000, USD_RATE),
            TokenUsageLine("b", 1000, 0, 1000, EUR_RATE),
        ],
        catalog_version=SYNTHETIC_VERSION,
    )
    assert cov.status == "mixed_currency"
    assert cov.total() is None and cov.currency is None
    assert cov.totals_by_currency == {"USD": Decimal("0.0025"), "EUR": Decimal("0.0025")}


# ---------------------------------------------------------------- service integration


@pytest.mark.asyncio
async def test_injected_catalog_gives_deterministic_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    catalog = _catalog({"azure:res-a": USD_RATE, "azure:res-b": USD_RATE})
    first = await _run(monkeypatch, catalog)
    second = await _run(monkeypatch, catalog)

    # res-a: 2193*2.5/1M + 8623*10/1M = 0.0917125 ; res-b: 1945*2.5/1M + 752*10/1M = 0.0123825
    # total raw 0.104095 -> 0.1041 (ROUND_HALF_UP at presentation only)
    assert first.total_tokens == 13513  # token counts unchanged, no double counting
    assert first.estimated_cost_usd == Decimal("0.1041")
    assert first.prompt_cost_usd == Decimal("0.0103")  # 0.010345
    assert first.completion_cost_usd == Decimal("0.0938")  # 0.09375
    wb = {w.workload_or_group: w for w in first.workload_breakdowns}
    assert wb["rg-res-a"].total_cost_usd == Decimal("0.0917")
    assert wb["rg-res-b"].total_cost_usd == Decimal("0.0124")
    assert first.service_breakdowns[0].total_cost_usd == Decimal("0.1041")
    assert first.model_breakdowns[0].prompt_rate_per_million == Decimal("2.5")
    assert SYNTHETIC_VERSION in first.service_breakdowns[0].pricing_source
    assert {r.rate_meter_source for r in first.usage_records} == {_SYN}
    assert "fully covered" in first.status_message
    # Deterministic: identical inputs -> identical outputs.
    assert second.estimated_cost_usd == first.estimated_cost_usd
    assert [r.estimated_cost_usd for r in second.usage_records] == [
        r.estimated_cost_usd for r in first.usage_records
    ]


@pytest.mark.asyncio
async def test_confirmed_free_usage_costs_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    res = await _run(monkeypatch, _catalog({"azure:res-a": USD_RATE, "azure:res-b": FREE_RATE}))
    records = {r.resource_name: r for r in res.usage_records}
    assert records["res-b"].estimated_cost_usd == Decimal("0.0000")
    assert records["res-a"].estimated_cost_usd == Decimal("0.0917")
    assert res.estimated_cost_usd == Decimal("0.0917")


@pytest.mark.asyncio
async def test_partial_pricing_reports_coverage_and_withholds_total(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    res = await _run(monkeypatch, _catalog({"azure:res-a": USD_RATE}))
    assert res.total_tokens == 13513
    assert res.estimated_cost_usd is None
    assert res.prompt_cost_usd is None and res.completion_cost_usd is None
    records = {r.resource_name: r for r in res.usage_records}
    assert records["res-a"].estimated_cost_usd == Decimal("0.0917")
    assert records["res-b"].estimated_cost_usd is None
    assert "Partial pricing coverage" in res.status_message
    assert "2697 tokens unpriced" in res.status_message
    wb = {w.workload_or_group: w for w in res.workload_breakdowns}
    assert wb["rg-res-a"].total_cost_usd == Decimal("0.0917")
    assert wb["rg-res-b"].total_cost_usd is None
    assert res.model_breakdowns[0].total_cost_usd is None


@pytest.mark.asyncio
async def test_mixed_currency_total_withheld(monkeypatch: pytest.MonkeyPatch) -> None:
    res = await _run(monkeypatch, _catalog({"azure:res-a": USD_RATE, "azure:res-b": EUR_RATE}))
    assert res.estimated_cost_usd is None
    records = {r.resource_name: r for r in res.usage_records}
    assert records["res-b"].currency == "EUR"
    assert records["res-b"].estimated_cost_usd is None  # never labelled as USD
    assert records["res-a"].estimated_cost_usd == Decimal("0.0917")
    assert "Mixed currencies" in res.status_message
    assert all(p.estimated_cost_usd is None for p in res.trend_points)


@pytest.mark.asyncio
async def test_default_service_leaves_cost_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    res = await _run(monkeypatch, None)
    assert res.total_tokens == 13513
    assert res.estimated_cost_usd is None
    assert all(r.estimated_cost_usd is None for r in res.usage_records)
    assert "Cost unknown" in res.status_message
