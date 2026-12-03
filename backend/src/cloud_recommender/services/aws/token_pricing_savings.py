"""Phase T1.3B: billing-derived effective pricing and the deterministic what-if savings engine.

All arithmetic is Decimal-safe and deterministic. Effective prices are observed historical rates
(cost / verified billed tokens), never official list prices. Savings are hypothetical scenario
results under explicit assumptions, never realized savings. No LLM is involved in any value here.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

from cloud_recommender.schemas.ai_token_finops import (
    AwsAiBillingItem,
    AwsEffectivePriceRow,
    AwsEffectivePricingSummary,
    AwsSavingsScenario,
)

TOKEN_CATEGORIES_FOR_RATES = (
    "uncached_input",
    "output",
    "cache_read",
    "cache_write",
    "ttl_cache_write",
)
MILLION = Decimal("1000000")
EIGHT_DP = Decimal("0.00000001")


def _q8(v: Decimal) -> Decimal:
    return v.quantize(EIGHT_DP, rounding=ROUND_HALF_UP)


def compute_effective_pricing(
    items: Sequence[AwsAiBillingItem], official_model_names: set[str]
) -> AwsEffectivePricingSummary:
    """Group verified billing rows into observed per-million-token rates."""
    cost: dict[tuple[str, str, str, str, str, str], Decimal] = defaultdict(Decimal)
    toks: dict[tuple[str, str, str, str, str, str], int] = defaultdict(int)
    model_cost: dict[str, Decimal] = defaultdict(Decimal)
    model_tokens: dict[str, int] = defaultdict(int)
    total = Decimal("0")
    priced_cost = Decimal("0")
    official_cost = Decimal("0")
    for it in items:
        model = it.model_alias or "Unattributed"
        c = Decimal(str(it.unblended_cost_usd))
        total += c
        if model.lower() in official_model_names:
            official_cost += c
        key = (
            model,
            it.token_category or "unknown",
            it.region,
            it.currency,
            it.billing_period_start.date().isoformat(),
            it.billing_period_end.date().isoformat(),
        )
        cost[key] += c
        if it.unit_verification_status == "VERIFIED" and it.normalized_tokens is not None:
            toks[key] += it.normalized_tokens
            model_cost[model] += c
            model_tokens[model] += it.normalized_tokens

    rows: list[AwsEffectivePriceRow] = []
    for gk, c in sorted(cost.items()):
        n = toks.get(gk, 0)
        rate = _q8(c / Decimal(n) * MILLION) if n > 0 else None
        if rate is not None:
            priced_cost += c
        rows.append(
            AwsEffectivePriceRow(
                model_alias=gk[0],
                token_category=gk[1],
                region=gk[2],
                currency=gk[3],
                interval_start=gk[4],
                interval_end=gk[5],
                observed_cost_usd=c,
                verified_billed_tokens=n,
                price_per_million_tokens_usd=rate,
                pricing_source="historical_effective_rate" if rate is not None else "unavailable",
                note=""
                if rate is not None
                else "No verified billed token quantity; rate not derivable.",
            )
        )
    blended = {
        m: (
            _q8(model_cost[m] / Decimal(model_tokens[m]) * MILLION) if model_tokens.get(m) else None
        )
        for m in sorted({r.model_alias for r in rows})
    }

    def pct(part: Decimal) -> Decimal | None:
        return (
            (part / total * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            if total > 0
            else None
        )

    return AwsEffectivePricingSummary(
        rows=rows,
        by_model_blended_per_million_usd=blended,
        effective_coverage_pct_of_cost=pct(priced_cost),
        official_catalog_coverage_pct_of_cost=pct(official_cost),
    )


def _unavailable(scenario_id: str, kind: str, title: str, gap: str) -> AwsSavingsScenario:
    return AwsSavingsScenario(
        scenario_id=scenario_id,
        kind=kind,  # type: ignore[arg-type]
        title=title,
        status="unavailable",
        evidence_gaps=[gap],
    )


_CATEGORY_SCENARIOS: dict[str, tuple[str, tuple[str, ...], str]] = {
    "output_token_reduction": (
        "Output-token reduction",
        ("output",),
        "billed output-token expenditure",
    ),
    "input_token_reduction": (
        "Unnecessary input-token elimination",
        ("uncached_input",),
        "billed uncached-input expenditure",
    ),
    "cache_read_reduction": (
        "Unnecessary cache-read token elimination",
        ("cache_read",),
        "billed cache-read expenditure",
    ),
    "cache_write_reduction": (
        "Unnecessary cache-write token elimination",
        ("cache_write", "ttl_cache_write"),
        "billed cache-write expenditure",
    ),
}


def proportional_reduction(
    kind: str,
    by_token_category: dict[str, Decimal],
    total_spend: Decimal | None,
    reduction_pct: Decimal,
) -> AwsSavingsScenario:
    """Proportional what-if: reduce a billed token category by ``reduction_pct`` at unchanged rates.

    Needs no official pricing: it only scales observed billed expenditure. Hypothetical, not realized.
    """
    title, categories, label = _CATEGORY_SCENARIOS[kind]
    scenario_id = f"t13-{kind.replace('_', '-')}"
    if not Decimal("0") <= reduction_pct <= Decimal("100"):
        raise ValueError("reduction_pct must be between 0 and 100.")
    baseline = sum((by_token_category.get(c, Decimal("0")) for c in categories), Decimal("0"))
    if baseline <= 0:
        return _unavailable(
            scenario_id, kind, title, f"No {label} observed in the selected evidence period."
        )
    savings = _q8(baseline * reduction_pct / Decimal("100"))
    return AwsSavingsScenario(
        scenario_id=scenario_id,
        kind=kind,  # type: ignore[arg-type]
        title=title,
        status="quantified",
        baseline_cost_usd=baseline,
        projected_cost_usd=_q8(baseline - savings),
        estimated_savings_usd=savings,
        estimated_savings_percent_of_baseline=reduction_pct,
        percent_of_total_spend=(
            (savings / total_spend * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if total_spend and total_spend > 0
            else None
        ),
        reduction_pct_assumed=reduction_pct,
        assumptions=[
            f"{reduction_pct}% reduction in {label} is a scenario assumption, not an observed or promised outcome.",
            "Unit rates and all other cost components are unchanged.",
            "Hypothetical savings only; not realized until validated after implementation.",
        ],
        confidence="medium",
        evidence_gaps=[
            "Aggregate billing cannot show whether the tokens being reduced are actually unnecessary; "
            "request-level telemetry is required to validate feasibility.",
        ],
        calculation=f"{baseline} x {reduction_pct}% = {savings} USD",
    )


def model_substitution(
    items: Sequence[AwsAiBillingItem],
    source_model: str,
    target_model: str,
    effective: AwsEffectivePricingSummary,
) -> AwsSavingsScenario:
    """Re-price the source model's verified billed tokens at the target's observed effective rates.

    Quantified only when the target has an observed effective rate for every token category the
    source consumed. Quality/workload compatibility is an assumption the user must validate.
    """
    title = f"Substitute {source_model} with {target_model}"
    sid = f"t13-model-substitution-{source_model}-{target_model}".lower().replace(" ", "-")
    src_cost = Decimal("0")
    projected = Decimal("0")
    target_rates: dict[str, Decimal] = {}
    for r in effective.rows:
        if r.model_alias == target_model and r.price_per_million_tokens_usd is not None:
            target_rates.setdefault(r.token_category, r.price_per_million_tokens_usd)
    missing: set[str] = set()
    for it in items:
        if (it.model_alias or "") != source_model:
            continue
        src_cost += Decimal(str(it.unblended_cost_usd))
        if it.unit_verification_status != "VERIFIED" or it.normalized_tokens is None:
            missing.add(f"{it.token_category or 'unknown'} (unverified token quantity)")
            continue
        rate = target_rates.get(it.token_category or "unknown")
        if rate is None:
            missing.add(f"{it.token_category or 'unknown'} (no observed {target_model} rate)")
            continue
        projected += Decimal(it.normalized_tokens) / MILLION * rate
    if src_cost <= 0:
        return _unavailable(
            sid, "model_substitution", title, f"No billed spend for {source_model} in this period."
        )
    if missing:
        return _unavailable(
            sid,
            "model_substitution",
            title,
            "Cannot price all consumed token categories: " + "; ".join(sorted(missing)),
        )
    projected = _q8(projected)
    savings = _q8(src_cost - projected)
    return AwsSavingsScenario(
        scenario_id=sid,
        kind="model_substitution",
        title=title,
        status="quantified",
        baseline_cost_usd=src_cost,
        projected_cost_usd=projected,
        estimated_savings_usd=savings,
        estimated_savings_percent_of_baseline=(savings / src_cost * Decimal("100")).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        ),
        assumptions=[
            f"{target_model} can serve the same workload at acceptable quality (unvalidated).",
            "Token volumes are unchanged; tokenizers differ between models, so counts may shift.",
            "Rates are historical effective rates observed on your bill, not current official list prices.",
        ],
        confidence="low",
        evidence_gaps=[
            "Workload quality/latency compatibility is not observable from billing data."
        ],
        calculation=f"sum(tokens_cat / 1e6 x {target_model} effective rate_cat) = {projected} vs billed {src_cost}",
    )


def build_default_scenarios(
    by_token_category: dict[str, Decimal],
    total_spend: Decimal | None,
    reduction_pct: Decimal = Decimal("15"),
) -> list[AwsSavingsScenario]:
    return [
        proportional_reduction(k, by_token_category, total_spend, reduction_pct)
        for k in _CATEGORY_SCENARIOS
    ]
