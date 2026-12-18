"""Shared deterministic financial calculations for Databricks FinOps (Phase 05.1).

Centralizes:
- Effective SKU pricing resolution (promotional -> effective_list -> default, FREE_TIER vs NO_PRICE)
- Strict Decimal aggregation without silent zero substitution for unavailable/mixed-currency data
- Canonical Rounding Policy (Phase 05.8-F): All internal sums and rollups preserve full
  Numeric(38, 18) Decimal precision. Display rounding (2 decimal places, ROUND_HALF_UP) is
  applied ONLY at final presentation per metric; never sum pre-rounded display subtotals.
- Unit-separated DBU / GB / DSU aggregation and effective USD/DBU rate calculation
- Persisted data freshness metadata calculation
- Cross-screen financial reconciliation helpers
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from cloud_recommender.schemas.billing_ingestion import BillingPriceRecord, BillingUsageRecord

_FREE_SKU_SUFFIXES = ("_FREE_USAGE", "_FREE_TIER")
_FREE_SKU_EXACT = frozenset({"GENIE_FREE_USAGE", "LAKEFLOW_CONNECT_FREE_USAGE"})


def is_free_tier_sku(sku_name: str) -> bool:
    """Return True when the SKU is an explicitly zero-rated free-tier meter."""
    upper = (sku_name or "").strip().upper()
    return upper in _FREE_SKU_EXACT or any(upper.endswith(suffix) for suffix in _FREE_SKU_SUFFIXES)


def is_confirmed_free_sku(sku_name: str) -> bool:
    """Return True when the SKU is an explicitly confirmed zero-rated free meter."""
    return is_free_tier_sku(sku_name)


@dataclass(frozen=True)
class EffectivePriceResult:
    """Result of resolving effective SKU pricing for one metered usage row."""

    effective_unit_price: Decimal | None
    effective_cost: Decimal | None
    pricing_matched: bool
    match_status: str
    cost_basis: str

    @property
    def pricing_status(self) -> str:
        """Alias of ``match_status`` for financial classification consumers."""
        return self.match_status


def resolve_effective_sku_price(
    usage_quantity: Decimal,
    sku_name: str,
    price_record: BillingPriceRecord | None = None,
    existing_effective_cost: Decimal | None = None,
) -> EffectivePriceResult:
    """Resolve effective unit price and cost using authoritative Databricks rate-card semantics.

    Precedence (matches ``BillingPriceRecord.selected_price``):
    1. ``price_effective_list`` (authoritative effective list rate; $0 confirmed-free SKUs stay ``CONFIRMED_FREE``)
    2. ``price_default`` (fallback list rate; ``price_promotional`` is never used as an override)
    3. Existing persisted ``effective_cost`` (when ``price_record`` is not supplied)
    4. Explicit confirmed-free SKUs (``$0.00``, ``CONFIRMED_FREE``)
    5. Otherwise unpriced (``effective_cost=None``, ``NO_PRICE``) — never silent zero.
    """
    if price_record is not None:
        unit_price = (
            price_record.price_effective_list
            if price_record.price_effective_list is not None
            else price_record.price_default
        )
        if unit_price is not None:
            if is_confirmed_free_sku(sku_name) and unit_price == Decimal("0"):
                return EffectivePriceResult(
                    effective_unit_price=Decimal("0"),
                    effective_cost=Decimal("0"),
                    pricing_matched=True,
                    match_status="CONFIRMED_FREE",
                    cost_basis="CONFIRMED_FREE",
                )
            return EffectivePriceResult(
                effective_unit_price=unit_price,
                effective_cost=usage_quantity * unit_price,
                pricing_matched=True,
                match_status="MATCHED",
                cost_basis="LIST_PRICE_ESTIMATE",
            )

    if is_confirmed_free_sku(sku_name) and (
        existing_effective_cost is None or existing_effective_cost == Decimal("0")
    ):
        return EffectivePriceResult(
            effective_unit_price=Decimal("0"),
            effective_cost=Decimal("0"),
            pricing_matched=True,
            match_status="CONFIRMED_FREE",
            cost_basis="CONFIRMED_FREE",
        )

    if existing_effective_cost is not None:
        unit_price = (
            existing_effective_cost / usage_quantity if usage_quantity != Decimal("0") else None
        )
        return EffectivePriceResult(
            effective_unit_price=unit_price,
            effective_cost=existing_effective_cost,
            pricing_matched=True,
            match_status="MATCHED",
            cost_basis="LIST_PRICE_ESTIMATE",
        )

    return EffectivePriceResult(
        effective_unit_price=None,
        effective_cost=None,
        pricing_matched=False,
        match_status="NO_PRICE",
        cost_basis="METERED_USAGE",
    )


@dataclass(frozen=True)
class FinancialAggregate:
    """Unit-separated, currency-safe financial aggregate over billing usage rows."""

    total_cost: Decimal | None
    dbu_cost: Decimal | None
    non_dbu_cost: Decimal | None
    total_dbu: Decimal | None
    effective_dbu_rate: Decimal | None
    allocated_cost: Decimal | None
    unallocated_cost: Decimal | None
    priced_row_count: int
    unpriced_row_count: int
    free_tier_row_count: int
    total_row_count: int
    pricing_coverage_ratio: float
    usage_by_unit: dict[str, Decimal] = field(default_factory=dict)
    cost_by_basis: dict[str, Decimal] = field(default_factory=dict)
    original_cost: Decimal | None = None
    retraction_cost: Decimal | None = None
    restatement_cost: Decimal | None = None
    duplicate_rows_excluded: int = 0
    currencies: tuple[str, ...] = ()
    single_currency: str | None = None
    is_mixed_currency: bool = False
    confirmed_free_dbu: Decimal = Decimal("0")
    priced_dbu: Decimal = Decimal("0")
    confirmed_free_row_count: int = 0
    estimated_list_cost: Decimal | None = None
    provider_reported_cost: Decimal | None = None
    invoice_reconciled_cost: Decimal | None = None


def charge_identity_key(rec: BillingUsageRecord) -> str:
    """Stable source-aware charge identity key for double-counting prevention (F02/F03)."""
    if getattr(rec, "source_row_hash", None):
        return f"hash:{rec.source_row_hash}"
    ns = f"{(rec.cloud or '').lower()}:{rec.account_id or ''}:{rec.workspace_id}"
    return (
        f"{ns}:{rec.record_id}:{getattr(rec, 'record_type', 'ORIGINAL')}:"
        f"{rec.sku_name}:{rec.usage_unit}:{rec.usage_start_time}:{rec.usage_quantity}"
    )


def deduplicate_charge_rows(
    rows: Sequence[BillingUsageRecord],
) -> tuple[list[BillingUsageRecord], int]:
    """Deduplicate billing rows by stable charge identity without hiding signed corrections."""
    seen: set[str] = set()
    unique: list[BillingUsageRecord] = []
    dups = 0
    for r in rows:
        key = charge_identity_key(r)
        if key in seen:
            dups += 1
            continue
        seen.add(key)
        unique.append(r)
    return unique, dups


def aggregate_billing_rows(
    rows: Sequence[BillingUsageRecord],
    owner_fn: Callable[[BillingUsageRecord], str | None] | None = None,
) -> FinancialAggregate:
    """Aggregate billing rows with strict Decimal precision and currency safety.

    Never converts or sums across multiple currencies. Returns ``None`` for monetary
    totals when no priced rows exist or when multiple currencies are present.
    """
    if not rows:
        return FinancialAggregate(
            total_cost=None,
            dbu_cost=None,
            non_dbu_cost=None,
            total_dbu=None,
            effective_dbu_rate=None,
            allocated_cost=None,
            unallocated_cost=None,
            priced_row_count=0,
            unpriced_row_count=0,
            free_tier_row_count=0,
            total_row_count=0,
            pricing_coverage_ratio=0.0,
        )

    unique_rows, dup_count = deduplicate_charge_rows(rows)
    currencies = tuple(
        sorted({r.currency for r in unique_rows if r.pricing_matched and r.currency})
    )
    is_mixed = len(currencies) > 1
    single_currency = currencies[0] if len(currencies) == 1 else None

    usage_by_unit: dict[str, Decimal] = {}
    cost_by_basis: dict[str, Decimal] = {}
    priced_count = 0
    unpriced_count = 0
    free_tier_count = 0
    confirmed_free_count = 0

    total_cost_acc = Decimal("0")
    dbu_cost_acc = Decimal("0")
    non_dbu_cost_acc = Decimal("0")
    allocated_acc = Decimal("0")
    unallocated_acc = Decimal("0")
    orig_acc = Decimal("0")
    retract_acc = Decimal("0")
    restate_acc = Decimal("0")
    confirmed_free_dbu_acc = Decimal("0")
    priced_dbu_acc = Decimal("0")
    list_est_acc = Decimal("0")
    provider_reported_acc = Decimal("0")
    invoice_reconciled_acc = Decimal("0")
    has_orig = False
    has_retract = False
    has_restate = False
    has_priced_dbu = False
    has_priced_non_dbu = False
    has_list_est = False
    has_provider_reported = False
    has_invoice_reconciled = False

    for r in unique_rows:
        unit = (r.usage_unit or "UNKNOWN").upper()
        usage_by_unit[unit] = usage_by_unit.get(unit, Decimal("0")) + r.usage_quantity

        row_match_status = str(getattr(r, "match_status", "") or "").upper()
        row_cost_basis = str(getattr(r, "cost_basis", "") or "").upper()
        is_confirmed_free = (
            is_confirmed_free_sku(r.sku_name)
            or row_match_status == "CONFIRMED_FREE"
            or row_cost_basis == "CONFIRMED_FREE"
        )
        if is_confirmed_free and (r.effective_cost is None or r.effective_cost == Decimal("0")):
            free_tier_count += 1
            confirmed_free_count += 1
            if unit == "DBU":
                confirmed_free_dbu_acc += r.usage_quantity
            cost_by_basis["CONFIRMED_FREE"] = cost_by_basis.get(
                "CONFIRMED_FREE", Decimal("0")
            ) + Decimal("0")
            continue

        if r.pricing_matched and r.effective_cost is not None and not is_mixed:
            priced_count += 1
            cost = r.effective_cost
            total_cost_acc += cost
            basis = str(getattr(r, "cost_basis", None) or "LIST_PRICE_ESTIMATE").upper()
            cost_by_basis[basis] = cost_by_basis.get(basis, Decimal("0")) + cost

            if basis == "LIST_PRICE_ESTIMATE":
                has_list_est = True
                list_est_acc += cost
            elif basis in ("PROVIDER_REPORTED", "PROVIDER_COST"):
                has_provider_reported = True
                provider_reported_acc += cost
            elif basis == "INVOICE_RECONCILED":
                has_invoice_reconciled = True
                invoice_reconciled_acc += cost

            rtype = str(getattr(r, "record_type", None) or "ORIGINAL").upper()
            if rtype == "RETRACTION":
                has_retract = True
                retract_acc += cost
            elif rtype == "RESTATEMENT":
                has_restate = True
                restate_acc += cost
            else:
                has_orig = True
                orig_acc += cost

            if unit == "DBU":
                has_priced_dbu = True
                dbu_cost_acc += cost
                priced_dbu_acc += r.usage_quantity
            else:
                has_priced_non_dbu = True
                non_dbu_cost_acc += cost

            owner = owner_fn(r) if owner_fn is not None else None
            if owner:
                allocated_acc += cost
            else:
                unallocated_acc += cost
        else:
            unpriced_count += 1

    total_dbu = usage_by_unit.get("DBU")
    total_cost = None if (is_mixed or priced_count == 0) else total_cost_acc
    dbu_cost = None if (is_mixed or not has_priced_dbu) else dbu_cost_acc
    non_dbu_cost = None if (is_mixed or not has_priced_non_dbu) else non_dbu_cost_acc
    allocated_cost = None if (is_mixed or priced_count == 0) else allocated_acc
    unallocated_cost = None if (is_mixed or priced_count == 0) else unallocated_acc

    effective_dbu_rate: Decimal | None = None
    if dbu_cost is not None and total_dbu is not None and total_dbu > Decimal("0"):
        effective_dbu_rate = dbu_cost / total_dbu

    dbu_rows = sum(1 for r in unique_rows if (r.usage_unit or "").upper() == "DBU")
    dbu_priced = sum(
        1
        for r in unique_rows
        if (r.usage_unit or "").upper() == "DBU"
        and (
            r.pricing_matched
            or is_confirmed_free_sku(r.sku_name)
            or str(getattr(r, "match_status", "") or "").upper() == "CONFIRMED_FREE"
        )
    )
    coverage = (
        round(dbu_priced / dbu_rows, 4)
        if dbu_rows > 0
        else (1.0 if (priced_count > 0 or free_tier_count > 0) else 0.0)
    )

    return FinancialAggregate(
        total_cost=total_cost,
        dbu_cost=dbu_cost,
        non_dbu_cost=non_dbu_cost,
        total_dbu=total_dbu,
        effective_dbu_rate=effective_dbu_rate,
        allocated_cost=allocated_cost,
        unallocated_cost=unallocated_cost,
        priced_row_count=priced_count,
        unpriced_row_count=unpriced_count,
        free_tier_row_count=free_tier_count,
        total_row_count=len(unique_rows),
        pricing_coverage_ratio=coverage,
        usage_by_unit=usage_by_unit,
        cost_by_basis=cost_by_basis,
        original_cost=None if is_mixed or not has_orig else orig_acc,
        retraction_cost=None if is_mixed or not has_retract else retract_acc,
        restatement_cost=None if is_mixed or not has_restate else restate_acc,
        duplicate_rows_excluded=dup_count,
        currencies=currencies,
        single_currency=single_currency,
        is_mixed_currency=is_mixed,
        confirmed_free_dbu=confirmed_free_dbu_acc,
        priced_dbu=priced_dbu_acc,
        confirmed_free_row_count=confirmed_free_count,
        estimated_list_cost=None if is_mixed or not has_list_est else list_est_acc,
        provider_reported_cost=(
            None if is_mixed or not has_provider_reported else provider_reported_acc
        ),
        invoice_reconciled_cost=(
            None if is_mixed or not has_invoice_reconciled else invoice_reconciled_acc
        ),
    )


@dataclass(frozen=True)
class DataFreshnessMetadata:
    """Persisted data freshness metadata for a workspace/scope."""

    earliest_usage_date: str | None
    latest_usage_date: str | None
    latest_ingested_at: str | None
    checkpoint_refreshed_at: str | None
    staleness_hours: float | None
    freshness_status: str
    record_count: int


def compute_data_freshness(
    rows: Sequence[BillingUsageRecord],
    checkpoint_refreshed_at: datetime | None = None,
    now: datetime | None = None,
) -> DataFreshnessMetadata:
    """Compute authoritative data freshness from persisted usage rows and checkpoints."""
    ref_now = now or datetime.now(UTC)
    if not rows:
        return DataFreshnessMetadata(
            earliest_usage_date=None,
            latest_usage_date=None,
            latest_ingested_at=None,
            checkpoint_refreshed_at=(
                checkpoint_refreshed_at.isoformat() if checkpoint_refreshed_at else None
            ),
            staleness_hours=None,
            freshness_status="SOURCE_UNAVAILABLE",
            record_count=0,
        )

    dates = [r.usage_date for r in rows if r.usage_date]
    earliest = min(dates) if dates else None
    latest = max(dates) if dates else None

    ingested_times: list[datetime] = []
    for r in rows:
        raw = getattr(r, "ingested_at", None)
        if isinstance(raw, datetime):
            ingested_times.append(raw if raw.tzinfo else raw.replace(tzinfo=UTC))
        elif isinstance(raw, str) and raw:
            try:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                ingested_times.append(dt if dt.tzinfo else dt.replace(tzinfo=UTC))
            except ValueError:
                pass

    latest_ingested = max(ingested_times) if ingested_times else None
    ref_ts = checkpoint_refreshed_at or latest_ingested
    if ref_ts is None and latest:
        try:
            ref_ts = datetime.strptime(latest, "%Y-%m-%d").replace(tzinfo=UTC)
        except ValueError:
            ref_ts = None

    staleness_hours: float | None = None
    if ref_ts is not None:
        if ref_ts.tzinfo is None:
            ref_ts = ref_ts.replace(tzinfo=UTC)
        staleness_hours = round(max(0.0, (ref_now - ref_ts).total_seconds() / 3600.0), 2)

    status = "INGESTED_HISTORICAL"
    if staleness_hours is not None and staleness_hours <= 24.0:
        status = "LIVE"
    elif staleness_hours is not None and staleness_hours > 168.0:
        status = "CACHED"

    return DataFreshnessMetadata(
        earliest_usage_date=earliest,
        latest_usage_date=latest,
        latest_ingested_at=latest_ingested.isoformat() if latest_ingested else None,
        checkpoint_refreshed_at=(
            checkpoint_refreshed_at.isoformat() if checkpoint_refreshed_at else None
        ),
        staleness_hours=staleness_hours,
        freshness_status=status,
        record_count=len(rows),
    )


def reconcile_scope_totals(
    rows: Sequence[BillingUsageRecord],
    owner_fn: Callable[[BillingUsageRecord], str | None] | None = None,
) -> dict[str, Any]:
    """Produce a deterministic financial reconciliation summary for a filtered scope."""
    agg = aggregate_billing_rows(rows, owner_fn=owner_fn)
    return {
        "total_cost": round(float(agg.total_cost), 2) if agg.total_cost is not None else None,
        "dbu_cost": round(float(agg.dbu_cost), 2) if agg.dbu_cost is not None else None,
        "non_dbu_cost": round(float(agg.non_dbu_cost), 2) if agg.non_dbu_cost is not None else None,
        "total_dbu": round(float(agg.total_dbu), 4) if agg.total_dbu is not None else None,
        "effective_dbu_rate": (
            round(float(agg.effective_dbu_rate), 4) if agg.effective_dbu_rate is not None else None
        ),
        "allocated_cost": (
            round(float(agg.allocated_cost), 2) if agg.allocated_cost is not None else None
        ),
        "unallocated_cost": (
            round(float(agg.unallocated_cost), 2) if agg.unallocated_cost is not None else None
        ),
        "priced_row_count": agg.priced_row_count,
        "unpriced_row_count": agg.unpriced_row_count,
        "free_tier_row_count": agg.free_tier_row_count,
        "total_row_count": agg.total_row_count,
        "pricing_coverage_ratio": agg.pricing_coverage_ratio,
        "cost_by_basis": {k: round(float(v), 2) for k, v in sorted(agg.cost_by_basis.items())},
        "original_cost": (
            round(float(agg.original_cost), 2) if agg.original_cost is not None else None
        ),
        "retraction_cost": (
            round(float(agg.retraction_cost), 2) if agg.retraction_cost is not None else None
        ),
        "restatement_cost": (
            round(float(agg.restatement_cost), 2) if agg.restatement_cost is not None else None
        ),
        "duplicate_rows_excluded": agg.duplicate_rows_excluded,
        "usage_by_unit": {k: round(float(v), 4) for k, v in sorted(agg.usage_by_unit.items())},
        "currency": agg.single_currency,
        "is_mixed_currency": agg.is_mixed_currency,
        "confirmed_free_dbu": round(float(agg.confirmed_free_dbu), 4),
        "priced_dbu": round(float(agg.priced_dbu), 4),
        "confirmed_free_row_count": agg.confirmed_free_row_count,
        "estimated_list_cost": (
            round(float(agg.estimated_list_cost), 2)
            if agg.estimated_list_cost is not None
            else None
        ),
        "provider_reported_cost": (
            round(float(agg.provider_reported_cost), 2)
            if agg.provider_reported_cost is not None
            else None
        ),
        "invoice_reconciled_cost": (
            round(float(agg.invoice_reconciled_cost), 2)
            if agg.invoice_reconciled_cost is not None
            else None
        ),
    }


def assess_freshness_dimensions(
    *,
    connection_health: str,
    authorization_status: str,
    rows: Sequence[BillingUsageRecord],
    checkpoint_refreshed_at: datetime | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Separate connection health, authorization, source watermark, completeness, and data age (F28)."""
    meta = compute_data_freshness(rows, checkpoint_refreshed_at=checkpoint_refreshed_at, now=now)
    agg = aggregate_billing_rows(rows)
    return {
        "connection_health": connection_health,
        "authorization_status": authorization_status,
        "source_watermark": meta.latest_usage_date,
        "earliest_usage_date": meta.earliest_usage_date,
        "last_sync_at": meta.checkpoint_refreshed_at or meta.latest_ingested_at,
        "data_age_hours": meta.staleness_hours,
        "completeness_ratio": agg.pricing_coverage_ratio,
        "freshness_status": meta.freshness_status,
        "record_count": meta.record_count,
    }
