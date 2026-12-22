"""Azure Historical Billing Persistence, Dynamic Date Filtering & Groq AI Intelligence."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import (
    AzureBillingSnapshotModel,
    AzureBillingSyncStateModel,
    AzureProviderBillingServiceModel,
)
from cloud_recommender.services.ai.groq_shared import SharedGroqClient
from cloud_recommender.services.billing.azure_csv_importer import AzureBillingCsvImporter
from cloud_recommender.services.databricks.groq_provider import redact_secrets

logger = structlog.get_logger(__name__)

DatePresetLiteral = Literal[
    "last_3_completed",
    "last_6_completed",
    "current_month",
    "previous_month",
    "ytd",
    "all",
    "custom",
]

_TABLES_ENSURED = False


async def ensure_azure_billing_tables(db: AsyncSession) -> None:
    """Ensure azure_billing_snapshots and azure_billing_sync_states exist in PostgreSQL."""
    global _TABLES_ENSURED
    if _TABLES_ENSURED:
        return
    conn = await db.connection()
    await conn.run_sync(
        lambda sync_conn: AzureBillingSnapshotModel.__table__.create(sync_conn, checkfirst=True)  # type: ignore[attr-defined]
    )
    await conn.run_sync(
        lambda sync_conn: AzureBillingSyncStateModel.__table__.create(sync_conn, checkfirst=True)  # type: ignore[attr-defined]
    )
    await conn.run_sync(
        lambda sync_conn: AzureProviderBillingServiceModel.__table__.create(  # type: ignore[attr-defined]
            sync_conn, checkfirst=True
        )
    )
    _TABLES_ENSURED = True


class MonthlyBillingPoint(BaseModel):
    billing_month: str
    label: str
    billing_period_start: str
    billing_period_end: str
    actual_cost: float
    currency: str = "USD"
    is_partial_period: bool = False
    mom_delta: float | None = None
    mom_pct: float | None = None
    data_source: str = "Historical CSV Snapshot"


class SpendingAnomalyInsight(BaseModel):
    anomaly_id: str
    billing_month: str
    severity: Literal["high", "medium", "info"]
    title: str
    description: str
    observed_cost: float
    baseline_cost: float | None = None
    delta_pct: float | None = None


class ForecastMetric(BaseModel):
    amount: float
    date: str
    currency: str = "USD"
    note: str = (
        "Separate forecast field excluded from actual expenditure totals. "
        "Export semantics (remaining vs full-month spend) are not assumed without confirmation."
    )


class ServiceBreakdownItem(BaseModel):
    service_family: str
    service_name: str
    actual_cost: float
    currency: str = "USD"
    share_pct: float = 0.0


class AzureHistoricalSummaryResponse(BaseModel):
    provider: Literal["azure"] = "azure"
    connection_id: str
    subscription_id: str
    date_preset: DatePresetLiteral
    applied_start_month: str | None = None
    applied_end_month: str | None = None
    half_open_start: str | None = None
    half_open_end: str | None = None
    granularity: str = "Monthly"
    granularity_limitation: str | None = None
    data_source: str = "Historical CSV Snapshot"
    availability_status: str = "accessible"
    source_filename: str | None = None
    source_checksum: str | None = None
    import_timestamp: str | None = None
    currency: str = "USD"
    total_actual_cost: float | None = None
    current_month_cost: float | None = None
    current_month_label: str | None = None
    current_month_is_partial: bool = False
    previous_month_cost: float | None = None
    previous_month_label: str | None = None
    average_completed_monthly_cost: float | None = None
    highest_month: MonthlyBillingPoint | None = None
    lowest_month: MonthlyBillingPoint | None = None
    mom_change_amount: float | None = None
    mom_change_pct: float | None = None
    forecast_metric: ForecastMetric | None = None
    monthly_series: list[MonthlyBillingPoint] = Field(default_factory=list)
    anomalies: list[SpendingAnomalyInsight] = Field(default_factory=list)
    breakdown_coverage: dict[str, Any] = Field(default_factory=dict)
    provider_subscription_total: float | None = None
    provider_monthly_series: list[MonthlyBillingPoint] = Field(default_factory=list)
    provider_service_breakdown: list[ServiceBreakdownItem] = Field(default_factory=list)
    sync_state: dict[str, Any] = Field(default_factory=dict)
    record_count: int = 0


class AzureAiSpendingFinding(BaseModel):
    title: str
    priority: Literal["high", "medium", "low"]
    executive_summary: str
    finding: str
    supporting_financial_evidence: list[str]
    recommendation: str
    implementation_steps: list[str]
    confidence: Literal["high", "medium", "low"]
    potential_impact: str
    missing_evidence: list[str]
    is_investigation_opportunity: bool = True


class AzureAiOutputSchema(BaseModel):
    executive_summary: str
    findings: list[AzureAiSpendingFinding] = Field(default_factory=list)


class AzureAiAnalysisResponse(BaseModel):
    status: Literal["READY", "CACHED", "APPROVAL_REQUIRED", "DISABLED", "NO_DATA"]
    connection_id: str
    subscription_id: str
    date_preset: DatePresetLiteral
    applied_start_month: str | None = None
    applied_end_month: str | None = None
    cache_key: str
    cache_hit: bool = False
    generated_at: str
    executive_summary: str = ""
    findings: list[AzureAiSpendingFinding] = Field(default_factory=list)
    groq_usage: dict[str, Any] = Field(default_factory=dict)
    message: str | None = None


_AI_CACHE: dict[str, AzureAiAnalysisResponse] = {}


def _month_label(ym: str) -> str:
    try:
        dt = datetime.strptime(ym + "-01", "%Y-%m-%d")
        return dt.strftime("%b %Y")
    except ValueError:
        return ym


def _next_month_start(ym: str) -> str:
    dt = datetime.strptime(ym + "-01", "%Y-%m-%d")
    if dt.month == 12:
        nxt = dt.replace(year=dt.year + 1, month=1, day=1)
    else:
        nxt = dt.replace(month=dt.month + 1, day=1)
    return nxt.strftime("%Y-%m-%d")


async def import_csv_to_db(
    db: AsyncSession,
    *,
    csv_text: str,
    owner_key: str,
    connection_id: str,
    subscription_id: str,
    source_filename: str = "cost-analysis.csv",
) -> dict[str, Any]:
    """Idempotently import Azure cost-analysis CSV into PostgreSQL."""
    await ensure_azure_billing_tables(db)
    importer = AzureBillingCsvImporter()
    res = importer.import_csv(
        csv_text,
        owner_key=owner_key,
        connection_id=connection_id,
        expected_subscription_id=subscription_id,
    )
    if res.quarantined_count > 0 and res.imported_count == 0:
        return {
            "imported_count": 0,
            "updated_count": 0,
            "duplicate_skipped_count": 0,
            "quarantined_count": res.quarantined_count,
            "quarantined_rows": [r.model_dump(mode="json") for r in res.quarantined_rows],
            "total_actual_cost": 0.0,
            "forecast_cost_usd": None,
            "currency": res.currency,
        }

    now = datetime.now(UTC)
    inserted = 0
    skipped = 0
    for rec in res.records:
        existing_stmt = select(AzureBillingSnapshotModel).where(
            AzureBillingSnapshotModel.owner_key == owner_key,
            AzureBillingSnapshotModel.connection_id == connection_id,
            AzureBillingSnapshotModel.subscription_id == subscription_id,
            AzureBillingSnapshotModel.billing_period_start == rec.billing_period_start,
            AzureBillingSnapshotModel.billing_period_end == rec.billing_period_end,
            AzureBillingSnapshotModel.granularity == "Monthly",
            AzureBillingSnapshotModel.record_type == rec.record_type,
        )
        existing = (await db.execute(existing_stmt)).scalar_one_or_none()
        if existing is not None:
            # Idempotent: do not duplicate; if checksum matches, count as duplicate skipped
            if existing.source_checksum == res.source_checksum:
                skipped += 1
                continue
            existing.actual_cost = rec.actual_cost_usd if rec.record_type == "actual" else None
            existing.forecast_cost = (
                rec.forecast_cost_usd if rec.record_type == "forecast" else None
            )
            existing.currency = rec.currency
            existing.is_partial_period = rec.is_partial_period
            existing.source_filename = source_filename
            existing.source_checksum = res.source_checksum
            existing.import_timestamp = now
            existing.data_source = "Historical CSV Snapshot"
            existing.availability_status = "partial" if rec.is_partial_period else "accessible"
            inserted += 1
        else:
            db.add(
                AzureBillingSnapshotModel(
                    owner_key=owner_key,
                    provider="azure",
                    connection_id=connection_id,
                    subscription_id=subscription_id,
                    billing_period_start=rec.billing_period_start,
                    billing_period_end=rec.billing_period_end,
                    billing_month=rec.billing_period_start[:7],
                    granularity="Monthly",
                    record_type=rec.record_type,
                    actual_cost=rec.actual_cost_usd if rec.record_type == "actual" else None,
                    forecast_cost=rec.forecast_cost_usd if rec.record_type == "forecast" else None,
                    currency=rec.currency,
                    is_partial_period=rec.is_partial_period,
                    source_filename=source_filename,
                    source_checksum=res.source_checksum,
                    import_timestamp=now,
                    data_source="Historical CSV Snapshot",
                    availability_status="partial" if rec.is_partial_period else "accessible",
                )
            )
            inserted += 1

    await db.commit()
    return {
        "imported_count": inserted,
        "duplicate_skipped_count": skipped,
        "quarantined_count": res.quarantined_count,
        "actual_records_count": sum(1 for r in res.records if r.record_type == "actual"),
        "forecast_records_count": sum(1 for r in res.records if r.record_type == "forecast"),
        "total_actual_cost": float(res.total_actual_cost),
        "total_actual_cost_exact": str(res.total_actual_cost),
        "forecast_cost_usd": float(res.forecast_cost_usd)
        if res.forecast_cost_usd is not None
        else None,
        "forecast_date": res.forecast_date,
        "currency": res.currency,
        "source_filename": source_filename,
        "source_checksum": res.source_checksum,
        "import_timestamp": now.isoformat(),
    }


async def upsert_live_cost_records_to_db(
    db: AsyncSession,
    *,
    owner_key: str,
    connection_id: str,
    subscription_id: str,
    monthly_totals: list[dict[str, Any]],
) -> int:
    """Replace overlapping equivalent monthly periods with Latest Provider API Sync."""
    await ensure_azure_billing_tables(db)
    now = datetime.now(UTC)
    count = 0
    for item in monthly_totals:
        ym = str(item["billing_month"])[:7]
        p_start = f"{ym}-01"
        p_end = _next_month_start(ym)
        cost_dec = Decimal(str(item["actual_cost"]))
        curr = str(item.get("currency") or "USD")
        is_partial = bool(item.get("is_partial_period", False))

        stmt = select(AzureBillingSnapshotModel).where(
            AzureBillingSnapshotModel.owner_key == owner_key,
            AzureBillingSnapshotModel.connection_id == connection_id,
            AzureBillingSnapshotModel.subscription_id == subscription_id,
            AzureBillingSnapshotModel.billing_period_start == p_start,
            AzureBillingSnapshotModel.billing_period_end == p_end,
            AzureBillingSnapshotModel.granularity == "Monthly",
            AzureBillingSnapshotModel.record_type == "actual",
        )
        existing = (await db.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            existing.actual_cost = cost_dec
            existing.currency = curr
            existing.is_partial_period = is_partial
            existing.data_source = "Latest Provider API Sync"
            existing.import_timestamp = now
            existing.availability_status = "partial" if is_partial else "accessible"
        else:
            db.add(
                AzureBillingSnapshotModel(
                    owner_key=owner_key,
                    provider="azure",
                    connection_id=connection_id,
                    subscription_id=subscription_id,
                    billing_period_start=p_start,
                    billing_period_end=p_end,
                    billing_month=ym,
                    granularity="Monthly",
                    record_type="actual",
                    actual_cost=cost_dec,
                    forecast_cost=None,
                    currency=curr,
                    is_partial_period=is_partial,
                    source_filename="cost-management-query-2026-06-01",
                    source_checksum="",
                    import_timestamp=now,
                    data_source="Latest Provider API Sync",
                    availability_status="partial" if is_partial else "accessible",
                )
            )
        count += 1

    await _upsert_sync_state(
        db,
        owner_key=owner_key,
        connection_id=connection_id,
        subscription_id=subscription_id,
        status_str="synced",
        http_status=200,
        error_message=None,
        retry_after_seconds=None,
        succeeded=True,
    )
    await db.commit()
    return count


async def record_live_sync_failure(
    db: AsyncSession,
    *,
    owner_key: str,
    connection_id: str,
    subscription_id: str,
    status_str: str,
    http_status: int | None,
    error_message: str,
    retry_after_seconds: int | None = None,
) -> None:
    """Record Cost Management API failure without overwriting existing historical snapshots."""
    await ensure_azure_billing_tables(db)
    await _upsert_sync_state(
        db,
        owner_key=owner_key,
        connection_id=connection_id,
        subscription_id=subscription_id,
        status_str=status_str,
        http_status=http_status,
        error_message=error_message,
        retry_after_seconds=retry_after_seconds,
        succeeded=False,
    )
    await db.commit()


async def _upsert_sync_state(
    db: AsyncSession,
    *,
    owner_key: str,
    connection_id: str,
    subscription_id: str,
    status_str: str,
    http_status: int | None,
    error_message: str | None,
    retry_after_seconds: int | None,
    succeeded: bool,
) -> None:
    now = datetime.now(UTC)
    stmt = select(AzureBillingSyncStateModel).where(
        AzureBillingSyncStateModel.owner_key == owner_key,
        AzureBillingSyncStateModel.connection_id == connection_id,
        AzureBillingSyncStateModel.subscription_id == subscription_id,
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        row = AzureBillingSyncStateModel(
            owner_key=owner_key,
            connection_id=connection_id,
            subscription_id=subscription_id,
            api_version="2026-06-01",
            last_attempt_at=now,
            last_successful_sync_at=now if succeeded else None,
            last_status=status_str,
            last_http_status=http_status,
            last_error_message=error_message,
            retry_after_seconds=retry_after_seconds,
        )
        db.add(row)
    else:
        row.api_version = "2026-06-01"
        row.last_attempt_at = now
        if succeeded:
            row.last_successful_sync_at = now
        row.last_status = status_str
        row.last_http_status = http_status
        row.last_error_message = error_message
        row.retry_after_seconds = retry_after_seconds


def _detect_anomalies(points: list[MonthlyBillingPoint]) -> list[SpendingAnomalyInsight]:
    """Deterministic anomaly detection over chronologically sorted monthly points."""
    if len(points) < 2:
        return []
    anomalies: list[SpendingAnomalyInsight] = []
    completed = [p for p in points if not p.is_partial_period]
    avg_completed = (
        sum(p.actual_cost for p in completed) / len(completed)
        if completed
        else sum(p.actual_cost for p in points) / len(points)
    )

    for p in points:
        if p.is_partial_period:
            anomalies.append(
                SpendingAnomalyInsight(
                    anomaly_id=f"partial-{p.billing_month}",
                    billing_month=p.billing_month,
                    severity="info",
                    title=f"Partial billing period ({p.label})",
                    description=(
                        f"{p.label} is a partial period (${p.actual_cost:,.2f}) and is excluded from "
                        f"completed-month averages."
                    ),
                    observed_cost=p.actual_cost,
                    baseline_cost=round(avg_completed, 2),
                )
            )
            continue

        if avg_completed > 0 and p.actual_cost >= avg_completed * 1.5:
            pct_above = ((p.actual_cost - avg_completed) / avg_completed) * 100
            anomalies.append(
                SpendingAnomalyInsight(
                    anomaly_id=f"peak-{p.billing_month}",
                    billing_month=p.billing_month,
                    severity="high",
                    title=f"Peak expenditure in {p.label}",
                    description=(
                        f"Spend reached ${p.actual_cost:,.2f} ({pct_above:.1f}% above completed-month "
                        f"average of ${avg_completed:,.2f}). Investigate compute/data workloads active in {p.label}."
                    ),
                    observed_cost=p.actual_cost,
                    baseline_cost=round(avg_completed, 2),
                    delta_pct=round(pct_above, 1),
                )
            )
        elif p.mom_pct is not None and abs(p.mom_pct) >= 45.0:
            direction = "surge" if p.mom_pct > 0 else "drop"
            anomalies.append(
                SpendingAnomalyInsight(
                    anomaly_id=f"mom-{p.billing_month}",
                    billing_month=p.billing_month,
                    severity="medium",
                    title=f"Sharp month-over-month {direction} in {p.label} ({p.mom_pct:+.1f}%)",
                    description=(
                        f"Monthly spend changed by ${p.mom_delta:+,.2f} ({p.mom_pct:+.1f}%) to "
                        f"${p.actual_cost:,.2f}."
                    ),
                    observed_cost=p.actual_cost,
                    baseline_cost=round(p.actual_cost - (p.mom_delta or 0.0), 2),
                    delta_pct=p.mom_pct,
                )
            )
    return anomalies


async def get_azure_historical_summary(
    db: AsyncSession,
    *,
    owner_key: str,
    connection_id: str,
    subscription_id: str,
    date_preset: DatePresetLiteral = "last_6_completed",
    start_month: str | None = None,
    end_month: str | None = None,
    arbitrary_daily_requested: bool = False,
) -> AzureHistoricalSummaryResponse:
    """Query persisted Azure billing records, apply month-aligned half-open filter, and compute deterministic KPIs."""
    await ensure_azure_billing_tables(db)

    stmt = (
        select(AzureBillingSnapshotModel)
        .where(
            AzureBillingSnapshotModel.owner_key == owner_key,
            AzureBillingSnapshotModel.connection_id == connection_id,
            AzureBillingSnapshotModel.subscription_id == subscription_id,
        )
        .order_by(AzureBillingSnapshotModel.billing_month.asc())
    )
    rows = list((await db.execute(stmt)).scalars().all())
    effective_conn_id = connection_id
    if not rows:
        sub_stmt = (
            select(AzureBillingSnapshotModel)
            .where(
                AzureBillingSnapshotModel.owner_key == owner_key,
                AzureBillingSnapshotModel.subscription_id == subscription_id,
            )
            .order_by(AzureBillingSnapshotModel.billing_month.asc())
        )
        rows = list((await db.execute(sub_stmt)).scalars().all())
        if rows:
            effective_conn_id = rows[0].connection_id

    sync_stmt = select(AzureBillingSyncStateModel).where(
        AzureBillingSyncStateModel.owner_key == owner_key,
        AzureBillingSyncStateModel.connection_id == connection_id,
        AzureBillingSyncStateModel.subscription_id == subscription_id,
    )
    sync_row = (await db.execute(sync_stmt)).scalar_one_or_none()
    sync_state = (
        {
            "api_version": sync_row.api_version,
            "last_attempt_at": sync_row.last_attempt_at.isoformat()
            if sync_row.last_attempt_at
            else None,
            "last_successful_sync_at": (
                sync_row.last_successful_sync_at.isoformat()
                if sync_row.last_successful_sync_at
                else None
            ),
            "last_status": sync_row.last_status,
            "last_http_status": sync_row.last_http_status,
            "last_error_message": sync_row.last_error_message,
            "retry_after_seconds": sync_row.retry_after_seconds,
        }
        if sync_row is not None
        else {"api_version": "2026-06-01", "last_status": "never_synced"}
    )

    actual_rows = [r for r in rows if r.record_type == "actual" and r.actual_cost is not None]
    forecast_rows = [r for r in rows if r.record_type == "forecast" and r.forecast_cost is not None]

    if not actual_rows:
        return AzureHistoricalSummaryResponse(
            connection_id=connection_id,
            subscription_id=subscription_id,
            date_preset=date_preset,
            availability_status="empty",
            sync_state=sync_state,
            breakdown_coverage={
                "subscription_monthly": False,
                "resource_group_breakdown": False,
                "service_breakdown": False,
                "regional_breakdown": False,
                "token_economics": False,
            },
        )

    # Sort chronologically
    actual_rows.sort(key=lambda r: r.billing_month)
    completed_rows = [r for r in actual_rows if not r.is_partial_period]

    # Select subset by date_preset
    if date_preset == "last_3_completed":
        filtered = completed_rows[-3:] if completed_rows else actual_rows[-3:]
    elif date_preset == "last_6_completed":
        filtered = completed_rows[-6:] if completed_rows else actual_rows[-6:]
    elif date_preset == "current_month":
        filtered = actual_rows[-1:]
    elif date_preset == "previous_month":
        filtered = completed_rows[-1:] if completed_rows else actual_rows[-2:-1]
    elif date_preset == "ytd":
        latest_year = actual_rows[-1].billing_month[:4]
        filtered = [r for r in actual_rows if r.billing_month.startswith(latest_year)]
    elif date_preset == "custom" and start_month and end_month:
        s_ym = start_month[:7]
        e_ym = end_month[:7]
        if s_ym > e_ym:
            s_ym, e_ym = e_ym, s_ym
        filtered = [r for r in actual_rows if s_ym <= r.billing_month <= e_ym]
    else:  # "all"
        filtered = actual_rows

    # Build chronological series with MoM delta against full historical sequence
    prev_by_month: dict[str, float] = {}
    for idx, r in enumerate(actual_rows):
        if idx > 0:
            prev_by_month[r.billing_month] = float(actual_rows[idx - 1].actual_cost or 0)

    series: list[MonthlyBillingPoint] = []
    for r in filtered:
        cost_f = float(r.actual_cost or 0)
        prev_val = prev_by_month.get(r.billing_month)
        mom_delta = (cost_f - prev_val) if prev_val is not None else None
        mom_pct = ((mom_delta / prev_val) * 100.0) if (mom_delta is not None and prev_val) else None
        series.append(
            MonthlyBillingPoint(
                billing_month=r.billing_month,
                label=_month_label(r.billing_month),
                billing_period_start=r.billing_period_start,
                billing_period_end=r.billing_period_end,
                actual_cost=cost_f,
                currency=r.currency,
                is_partial_period=r.is_partial_period,
                mom_delta=round(mom_delta, 4) if mom_delta is not None else None,
                mom_pct=round(mom_pct, 2) if mom_pct is not None else None,
                data_source=r.data_source,
            )
        )

    total_actual = sum((Decimal(str(r.actual_cost)) for r in filtered), Decimal("0"))
    completed_in_filter = [p for p in series if not p.is_partial_period]
    avg_completed = (
        sum(p.actual_cost for p in completed_in_filter) / len(completed_in_filter)
        if completed_in_filter
        else (
            sum(float(r.actual_cost or 0) for r in completed_rows) / len(completed_rows)
            if completed_rows
            else None
        )
    )

    latest_point = series[-1] if series else None
    prev_point = series[-2] if len(series) >= 2 else None
    highest = max(series, key=lambda p: p.actual_cost) if series else None
    lowest = min(series, key=lambda p: p.actual_cost) if series else None

    forecast_metric: ForecastMetric | None = None
    if forecast_rows:
        f_row = forecast_rows[-1]
        forecast_metric = ForecastMetric(
            amount=float(f_row.forecast_cost or 0),
            date=f_row.billing_period_start,
            currency=f_row.currency,
        )

    applied_start = series[0].billing_month if series else None
    applied_end = series[-1].billing_month if series else None
    latest_meta = actual_rows[-1]

    limitation = (
        "Monthly snapshot provides month-level aggregates only; arbitrary daily ranges require Cost Management Query API (2026-06-01) Daily sync."
        if arbitrary_daily_requested
        else None
    )

    # Query Historical Provider Billing service breakdown for the exact same month range
    svc_breakdown: list[ServiceBreakdownItem] = []
    prov_monthly: list[MonthlyBillingPoint] = []
    prov_total: float | None = None
    if applied_start and applied_end:
        svc_stmt = select(AzureProviderBillingServiceModel).where(
            AzureProviderBillingServiceModel.owner_key == owner_key,
            AzureProviderBillingServiceModel.connection_id == effective_conn_id,
            AzureProviderBillingServiceModel.subscription_id == subscription_id,
            AzureProviderBillingServiceModel.billing_month >= applied_start,
            AzureProviderBillingServiceModel.billing_month <= applied_end,
        )
        svc_rows = list((await db.execute(svc_stmt)).scalars().all())
        if svc_rows:
            by_svc: dict[tuple[str, str], float] = {}
            by_month_prov: dict[str, float] = {}
            prov_sum = Decimal("0")
            for sr in svc_rows:
                prov_sum += sr.actual_cost
                key = (sr.service_family, sr.service_name)
                by_svc[key] = by_svc.get(key, 0.0) + float(sr.actual_cost)
                by_month_prov[sr.billing_month] = by_month_prov.get(sr.billing_month, 0.0) + float(
                    sr.actual_cost
                )
            prov_total = float(prov_sum)
            svc_breakdown = [
                ServiceBreakdownItem(
                    service_family=fam,
                    service_name=sn,
                    actual_cost=round(val, 6),
                    currency=svc_rows[0].currency,
                    share_pct=round((val / prov_total) * 100.0, 2) if prov_total > 0 else 0.0,
                )
                for (fam, sn), val in sorted(by_svc.items(), key=lambda kv: kv[1], reverse=True)
            ]
            sorted_months = sorted(by_month_prov.keys())
            for idx_m, ym in enumerate(sorted_months):
                m_cost = round(by_month_prov[ym], 6)
                prev_m = by_month_prov[sorted_months[idx_m - 1]] if idx_m > 0 else None
                m_delta = (m_cost - prev_m) if prev_m is not None else None
                m_pct = ((m_delta / prev_m) * 100.0) if (m_delta is not None and prev_m) else None
                prov_monthly.append(
                    MonthlyBillingPoint(
                        billing_month=ym,
                        label=_month_label(ym),
                        billing_period_start=f"{ym}-01",
                        billing_period_end=_next_month_start(ym),
                        actual_cost=m_cost,
                        currency=svc_rows[0].currency,
                        is_partial_period=False,
                        mom_delta=round(m_delta, 4) if m_delta is not None else None,
                        mom_pct=round(m_pct, 2) if m_pct is not None else None,
                        data_source="Azure Historical Billing",
                    )
                )

    return AzureHistoricalSummaryResponse(
        connection_id=connection_id,
        subscription_id=subscription_id,
        date_preset=date_preset,
        applied_start_month=applied_start,
        applied_end_month=applied_end,
        half_open_start=f"{applied_start}-01" if applied_start else None,
        half_open_end=_next_month_start(applied_end) if applied_end else None,
        granularity="Monthly",
        granularity_limitation=limitation,
        data_source=latest_meta.data_source,
        availability_status="partial" if any(p.is_partial_period for p in series) else "accessible",
        source_filename=latest_meta.source_filename,
        source_checksum=latest_meta.source_checksum,
        import_timestamp=latest_meta.import_timestamp.isoformat(),
        currency=latest_meta.currency,
        total_actual_cost=float(total_actual),
        current_month_cost=latest_point.actual_cost if latest_point else None,
        current_month_label=latest_point.label if latest_point else None,
        current_month_is_partial=latest_point.is_partial_period if latest_point else False,
        previous_month_cost=prev_point.actual_cost if prev_point else None,
        previous_month_label=prev_point.label if prev_point else None,
        average_completed_monthly_cost=round(avg_completed, 6)
        if avg_completed is not None
        else None,
        highest_month=highest,
        lowest_month=lowest,
        mom_change_amount=latest_point.mom_delta if latest_point else None,
        mom_change_pct=latest_point.mom_pct if latest_point else None,
        forecast_metric=forecast_metric,
        monthly_series=series,
        anomalies=_detect_anomalies(series),
        breakdown_coverage={
            "subscription_monthly": True,
            "resource_group_breakdown": False,
            "service_breakdown": bool(svc_breakdown),
            "regional_breakdown": False,
            "token_economics": False,
            "note": (
                "Subscription-scope service breakdown loaded from Historical Provider Billing (kept separate from Resource Group expenditure). "
                "Resource-group, regional, and token-count details require Cost Details / Monitor telemetry."
                if svc_breakdown
                else "Supplied CSV provides subscription-level monthly totals only. Resource/service/regional breakdowns and AI Token Economics require Cost Management API or Azure Monitor telemetry."
            ),
        },
        provider_subscription_total=prov_total,
        provider_monthly_series=prov_monthly,
        provider_service_breakdown=svc_breakdown,
        sync_state=sync_state,
        record_count=len(series),
    )


async def analyze_azure_spending_with_ai(
    db: AsyncSession,
    *,
    owner_key: str,
    connection_id: str,
    subscription_id: str,
    date_preset: DatePresetLiteral = "last_6_completed",
    start_month: str | None = None,
    end_month: str | None = None,
    approved: bool = False,
    force: bool = False,
    settings: Settings | None = None,
) -> AzureAiAnalysisResponse:
    """Run Groq AI spending analysis over deterministic Azure billing evidence (explicit approval only)."""
    summary = await get_azure_historical_summary(
        db,
        owner_key=owner_key,
        connection_id=connection_id,
        subscription_id=subscription_id,
        date_preset=date_preset,
        start_month=start_month,
        end_month=end_month,
    )
    if summary.record_count == 0:
        return AzureAiAnalysisResponse(
            status="NO_DATA",
            connection_id=connection_id,
            subscription_id=subscription_id,
            date_preset=date_preset,
            cache_key="",
            generated_at=datetime.now(UTC).isoformat(),
            message="No historical Azure billing data imported for this subscription.",
        )

    cfg = settings or get_settings()
    raw_key = json.dumps(
        {
            "owner": owner_key,
            "conn": connection_id,
            "sub": subscription_id,
            "preset": date_preset,
            "start": summary.applied_start_month,
            "end": summary.applied_end_month,
            "checksum": summary.source_checksum or "live",
            "model": cfg.groq_model,
        },
        sort_keys=True,
    )
    cache_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:24]

    if not force and cache_key in _AI_CACHE:
        cached = _AI_CACHE[cache_key]
        return cached.model_copy(update={"status": "CACHED", "cache_hit": True})

    if not approved:
        return AzureAiAnalysisResponse(
            status="APPROVAL_REQUIRED",
            connection_id=connection_id,
            subscription_id=subscription_id,
            date_preset=date_preset,
            applied_start_month=summary.applied_start_month,
            applied_end_month=summary.applied_end_month,
            cache_key=cache_key,
            generated_at=datetime.now(UTC).isoformat(),
            message="Explicit human approval is required before calling Groq AI.",
        )

    client = SharedGroqClient(settings=cfg)
    readiness = client.readiness()
    if not readiness.ready:
        return AzureAiAnalysisResponse(
            status="DISABLED",
            connection_id=connection_id,
            subscription_id=subscription_id,
            date_preset=date_preset,
            applied_start_month=summary.applied_start_month,
            applied_end_month=summary.applied_end_month,
            cache_key=cache_key,
            generated_at=datetime.now(UTC).isoformat(),
            message="; ".join(readiness.blocking_reasons) or "Groq AI is disabled or unconfigured.",
        )

    evidence = redact_secrets(
        json.dumps(
            {
                "subscription_id": subscription_id,
                "date_preset": date_preset,
                "period": f"{summary.applied_start_month} to {summary.applied_end_month}",
                "currency": summary.currency,
                "total_actual_cost": summary.total_actual_cost,
                "provider_subscription_total": summary.provider_subscription_total,
                "provider_service_breakdown": [
                    s.model_dump() for s in summary.provider_service_breakdown[:12]
                ],
                "average_completed_monthly_cost": summary.average_completed_monthly_cost,
                "highest_month": summary.highest_month.model_dump()
                if summary.highest_month
                else None,
                "lowest_month": summary.lowest_month.model_dump() if summary.lowest_month else None,
                "forecast_metric": summary.forecast_metric.model_dump()
                if summary.forecast_metric
                else None,
                "monthly_series": [p.model_dump() for p in summary.monthly_series],
                "anomalies": [a.model_dump() for a in summary.anomalies],
                "data_granularity_note": "Subscription-level monthly aggregates only; no service, resource, or token-level breakdown in CSV.",
            },
            indent=2,
        )
    )

    system_prompt = (
        "You are a Senior Cloud FinOps Analyst reviewing verified Azure subscription billing evidence. "
        "STRICT RULES: "
        "1) Cite ONLY numbers present in the supplied JSON evidence. "
        "2) NEVER invent service names, resource IDs, CPU utilization, savings amounts, or token counts. "
        "3) Since only subscription-level monthly totals are present, classify every optimization item as an "
        "'investigation opportunity' (is_investigation_opportunity=true) and list the missing evidence required "
        "(e.g., Cost Management ServiceName/ResourceId breakdown, Azure Monitor metrics). "
        "4) Address any major peaks, drops, rebounds, partial periods, and separate forecast fields visible in the selected period."
    )
    user_prompt = (
        f"Analyze the following verified Azure subscription billing evidence for {summary.applied_start_month} "
        f"through {summary.applied_end_month}:\n\n{evidence}"
    )

    try:
        groq_res = await client.complete_structured(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=AzureAiOutputSchema,
            tag="azure_billing_evidence",
        )
        parsed: AzureAiOutputSchema = groq_res.payload  # type: ignore[assignment]
    except Exception as exc:
        logger.warning(
            "azure_ai_spending_analysis_fallback",
            error_type=type(exc).__name__,
            subscription_id=subscription_id,
        )
        return AzureAiAnalysisResponse(
            status="DISABLED",
            connection_id=connection_id,
            subscription_id=subscription_id,
            date_preset=date_preset,
            applied_start_month=summary.applied_start_month,
            applied_end_month=summary.applied_end_month,
            cache_key=cache_key,
            generated_at=datetime.now(UTC).isoformat(),
            message=(
                f"AI explanation unavailable ({type(exc).__name__}); "
                "deterministic billing analytics and anomalies remain preserved."
            ),
        )
    result = AzureAiAnalysisResponse(
        status="READY",
        connection_id=connection_id,
        subscription_id=subscription_id,
        date_preset=date_preset,
        applied_start_month=summary.applied_start_month,
        applied_end_month=summary.applied_end_month,
        cache_key=cache_key,
        cache_hit=False,
        generated_at=datetime.now(UTC).isoformat(),
        executive_summary=parsed.executive_summary,
        findings=parsed.findings,
        groq_usage={
            "model": groq_res.model,
            "prompt_tokens": groq_res.prompt_tokens,
            "completion_tokens": groq_res.completion_tokens,
            "total_tokens": groq_res.total_tokens,
            "latency_ms": groq_res.latency_ms,
            "used_fallback_model": groq_res.used_fallback_model,
            "internal_finops_usage": True,
        },
    )
    _AI_CACHE[cache_key] = result
    return result
