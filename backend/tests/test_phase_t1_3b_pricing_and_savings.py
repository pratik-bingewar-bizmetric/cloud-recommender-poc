"""Phase T1.3B — effective pricing and deterministic savings engine (no network, no LLM)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from cloud_recommender.schemas.ai_token_finops import AwsAiBillingItem
from cloud_recommender.services.aws.token_pricing_savings import (
    build_default_scenarios,
    compute_effective_pricing,
    model_substitution,
    proportional_reduction,
)

S, E = datetime(2026, 9, 1, tzinfo=UTC), datetime(2026, 10, 1, tzinfo=UTC)


def item(
    model: str, cat: str, cost: str, tokens: int | None, verified: bool = True
) -> AwsAiBillingItem:
    return AwsAiBillingItem(
        service_name=f"{model} (Amazon Bedrock Edition)",
        usage_type=f"USE1-{cat}",
        model_alias=model,
        region="us-east-1",
        billing_period_start=S,
        billing_period_end=E,
        unit="1M tokens" if verified else "Units",
        usage_quantity=Decimal("1"),
        normalized_tokens=tokens,
        unblended_cost_usd=Decimal(cost),
        token_category=cat,  # type: ignore[arg-type]
        unit_verification_status="VERIFIED" if verified else "UNVERIFIED_UNIT",
    )


def test_reference_15_percent_output_reduction_is_exact() -> None:
    sc = proportional_reduction(
        "output_token_reduction",
        {"output": Decimal("16.444789")},
        Decimal("67.956745"),
        Decimal("15"),
    )
    assert sc.status == "quantified" and sc.hypothetical is True
    assert sc.estimated_savings_usd == Decimal("2.46671835")
    assert sc.projected_cost_usd == Decimal("13.97807065")
    assert sc.percent_of_total_spend == Decimal("3.63")
    assert sc.generation_source == "deterministic_engine_v1"


def test_september_category_baseline_scenarios_and_unavailable_without_evidence() -> None:
    cats = {
        "cache_read": Decimal("32.509142"),
        "cache_write": Decimal("18.507363"),
        "output": Decimal("16.444789"),
        "uncached_input": Decimal("0.495451"),
    }
    scs = {s.kind: s for s in build_default_scenarios(cats, Decimal("67.956745"))}
    assert scs["cache_read_reduction"].estimated_savings_usd == Decimal("4.87637130")
    assert scs["input_token_reduction"].estimated_savings_usd == Decimal("0.07431765")
    empty = proportional_reduction("cache_write_reduction", {}, Decimal("1"), Decimal("10"))
    assert empty.status == "unavailable" and empty.estimated_savings_usd is None


def test_reduction_bounds_validated() -> None:
    with pytest.raises(ValueError):
        proportional_reduction(
            "output_token_reduction", {"output": Decimal("1")}, None, Decimal("101")
        )


def test_effective_pricing_formula_and_unavailable_rows() -> None:
    items = [
        item("Claude Opus 5", "output", "15.00", 1_000_000),
        item("Claude Opus 5", "unknown", "2.00", None, verified=False),
    ]
    eff = compute_effective_pricing(items, {"claude sonnet 4.5"})
    out = next(r for r in eff.rows if r.token_category == "output")
    assert (
        out.price_per_million_tokens_usd == Decimal("15.00000000")
        and out.pricing_source == "historical_effective_rate"
    )
    unk = next(r for r in eff.rows if r.token_category == "unknown")
    assert unk.price_per_million_tokens_usd is None and unk.pricing_source == "unavailable"
    assert eff.effective_coverage_pct_of_cost == Decimal("88.2")  # 15 / 17
    assert eff.official_catalog_coverage_pct_of_cost == Decimal(
        "0.0"
    )  # official coverage kept separate


def test_model_substitution_requires_observed_target_rates() -> None:
    items = [
        item("Big", "output", "30.00", 1_000_000),
        item("Small", "output", "3.00", 1_000_000),
        item("Big", "cache_read", "5.00", 5_000_000),
    ]
    eff = compute_effective_pricing(items, set())
    sc = model_substitution(items, "Big", "Small", eff)
    assert sc.status == "unavailable"  # Small has no cache_read rate
    assert "cache_read" in sc.evidence_gaps[0]
    ok_items = items[:2]
    sc2 = model_substitution(ok_items, "Big", "Small", compute_effective_pricing(ok_items, set()))
    assert sc2.status == "quantified" and sc2.estimated_savings_usd == Decimal("27.00000000")
    assert sc2.confidence == "low" and sc2.hypothetical is True
