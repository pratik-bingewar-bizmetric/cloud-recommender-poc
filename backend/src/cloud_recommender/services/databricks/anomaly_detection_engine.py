"""Deterministic Statistical Anomaly Detection & Alert Lifecycle Engine (Phase 05.6).

Supports:
- Metrics: cost, DBU, token, model spend, resource utilization, and budget breaches.
- Statistics: rolling mean/median baselines, % deviation, MAD (Median Absolute Deviation),
  modified Z-score, standard Z-score, minimum sample requirements, and day-of-week comparison.
- Explicit data-quality separation:
  - CONFIRMED_ANOMALY vs PROVISIONAL_ANOMALY
  - INCOMPLETE_SOURCE_WINDOW
  - INSUFFICIENT_HISTORICAL_DATA
  - INGESTION_DELAY
  - MISSING_DATA (never classified as zero consumption!)
- Alert lifecycle (OPEN -> ACKNOWLEDGED -> RESOLVED, plus SUPPRESSED) with
  deduplication, cooldowns, severity scoring, and PostgreSQL persistence for
  ``FinopsAlertEventModel``.
"""

from __future__ import annotations

import statistics
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from enum import StrEnum

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.db.models import FinopsAlertEventModel
from cloud_recommender.db.session import get_session_factory
from cloud_recommender.schemas.finops import AlertLifecycleContract

logger = structlog.get_logger(__name__)


class AnomalyMetricCategory(StrEnum):
    """Supported FinOps anomaly detection metric categories."""

    COST = "COST"
    DBU = "DBU"
    TOKEN = "TOKEN"
    MODEL_SPEND = "MODEL_SPEND"
    RESOURCE_UTILIZATION = "RESOURCE_UTILIZATION"
    BUDGET_BREACH = "BUDGET_BREACH"


class AnomalyClassification(StrEnum):
    """Explicit anomaly and data-quality classification."""

    NORMAL = "NORMAL"
    CONFIRMED_ANOMALY = "CONFIRMED_ANOMALY"
    PROVISIONAL_ANOMALY = "PROVISIONAL_ANOMALY"
    INCOMPLETE_SOURCE_WINDOW = "INCOMPLETE_SOURCE_WINDOW"
    INSUFFICIENT_HISTORICAL_DATA = "INSUFFICIENT_HISTORICAL_DATA"
    INGESTION_DELAY = "INGESTION_DELAY"
    MISSING_DATA = "MISSING_DATA"


class AlertStatus(StrEnum):
    """Alert lifecycle states matching ``AlertLifecycleContract``."""

    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"
    SUPPRESSED = "SUPPRESSED"


_ALLOWED_TRANSITIONS: dict[AlertStatus, frozenset[AlertStatus]] = {
    AlertStatus.OPEN: frozenset(
        {AlertStatus.ACKNOWLEDGED, AlertStatus.RESOLVED, AlertStatus.SUPPRESSED}
    ),
    AlertStatus.ACKNOWLEDGED: frozenset({AlertStatus.RESOLVED, AlertStatus.SUPPRESSED}),
    AlertStatus.SUPPRESSED: frozenset({AlertStatus.OPEN, AlertStatus.RESOLVED}),
    AlertStatus.RESOLVED: frozenset(),
}


class InvalidAlertTransitionError(ValueError):
    """Raised when an invalid alert lifecycle state transition is attempted."""


class ObservationPoint(BaseModel):
    """Single time-window observation. ``value=None`` or ``is_missing=True`` means no data."""

    timestamp: datetime
    value: float | None = None
    is_missing: bool = False
    completeness_ratio: float = Field(default=1.0, ge=0.0, le=1.0)
    ingested_at: datetime | None = None


class AnomalyDetectionConfig(BaseModel):
    """Thresholds and statistical parameters for deterministic anomaly detection."""

    min_samples: int = Field(default=7, ge=2)
    min_dow_samples: int = Field(default=3, ge=2)
    z_score_threshold: float = Field(default=2.5, gt=0.0)
    mad_z_score_threshold: float = Field(default=3.0, gt=0.0)
    pct_deviation_threshold: float = Field(default=35.0, ge=0.0)
    completeness_threshold: float = Field(default=0.90, gt=0.0, le=1.0)
    max_ingestion_delay_hours: float = Field(default=6.0, gt=0.0)
    budget_limit_usd: float | None = None
    cooldown_hours: int = Field(default=24, ge=1)


class AnomalyDetectionResult(BaseModel):
    """Deterministic anomaly detection output with full statistical & quality provenance."""

    workspace_id: str
    category: AnomalyMetricCategory
    classification: AnomalyClassification
    is_anomaly: bool
    is_provisional: bool
    current_value: float | None = None
    baseline_mean: float | None = None
    baseline_median: float | None = None
    baseline_std: float | None = None
    baseline_mad: float | None = None
    dow_baseline_mean: float | None = None
    pct_deviation: float | None = None
    dow_pct_deviation: float | None = None
    z_score: float | None = None
    mad_z_score: float | None = None
    valid_sample_count: int = 0
    missing_sample_count: int = 0
    completeness_ratio: float = 1.0
    ingestion_delay_hours: float | None = None
    severity: str = "LOW"
    financial_impact_usd: float | None = None
    reason: str
    alert: AlertLifecycleContract | None = None


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _compute_severity(
    *,
    category: AnomalyMetricCategory,
    z_score: float | None,
    mad_z_score: float | None,
    pct_deviation: float | None,
    financial_impact_usd: float | None,
    budget_breach_pct: float | None = None,
) -> str:
    if category == AnomalyMetricCategory.BUDGET_BREACH or (
        budget_breach_pct is not None and budget_breach_pct > 0
    ):
        if budget_breach_pct is not None and budget_breach_pct >= 25.0:
            return "CRITICAL"
        return "HIGH"

    max_z = max(abs(z_score or 0.0), abs(mad_z_score or 0.0))
    abs_pct = abs(pct_deviation or 0.0)
    impact = abs(financial_impact_usd or 0.0)

    if max_z >= 5.0 or abs_pct >= 150.0 or impact >= 5000.0:
        return "CRITICAL"
    if max_z >= 3.5 or abs_pct >= 75.0 or impact >= 1000.0:
        return "HIGH"
    if max_z >= 2.5 or abs_pct >= 35.0 or impact >= 200.0:
        return "MEDIUM"
    return "LOW"


def _build_dedup_key(
    workspace_id: str, category: AnomalyMetricCategory, resource_scope: str = "workspace"
) -> str:
    return f"{workspace_id}:{category.value}:{resource_scope}"


def detect_metric_anomaly(
    *,
    workspace_id: str,
    category: AnomalyMetricCategory,
    history: Sequence[ObservationPoint],
    current: ObservationPoint,
    config: AnomalyDetectionConfig | None = None,
    reference_time: datetime | None = None,
    resource_scope: str = "workspace",
    unit_cost_usd: float | None = None,
) -> AnomalyDetectionResult:
    """Detect statistical anomalies while separating missing data, delays, and partial windows.

    Crucially, ``value=None`` or ``is_missing=True`` points are excluded from baseline
    statistics and are NEVER treated as ``0.0`` consumption.
    """
    cfg = config or AnomalyDetectionConfig()
    ref_time = _ensure_utc(reference_time or datetime.now(UTC))

    # Filter out missing-data windows; never substitute 0.0
    valid_history = [p for p in history if p.value is not None and not p.is_missing]
    missing_count = len(history) - len(valid_history)

    latest_ingested = current.ingested_at
    if latest_ingested is None and valid_history:
        ingested_times = [p.ingested_at for p in valid_history if p.ingested_at is not None]
        if ingested_times:
            latest_ingested = max(ingested_times)

    delay_hours: float | None = None
    if latest_ingested is not None:
        delay_hours = round(
            max(0.0, (ref_time - _ensure_utc(latest_ingested)).total_seconds() / 3600.0), 2
        )
    has_ingestion_delay = (
        delay_hours is not None and delay_hours > cfg.max_ingestion_delay_hours
    )
    is_incomplete_window = current.completeness_ratio < cfg.completeness_threshold

    # 1. Missing current observation -> NEVER classify as zero consumption
    if current.value is None or current.is_missing:
        classification = (
            AnomalyClassification.INGESTION_DELAY
            if has_ingestion_delay
            else AnomalyClassification.MISSING_DATA
        )
        reason = (
            f"Current observation is missing while ingestion lag is {delay_hours}h "
            f"(>{cfg.max_ingestion_delay_hours}h threshold); missing data is not treated as zero consumption."
            if has_ingestion_delay
            else "Current observation window has missing data; excluded from anomaly scoring and never treated as zero."
        )
        return AnomalyDetectionResult(
            workspace_id=workspace_id,
            category=category,
            classification=classification,
            is_anomaly=False,
            is_provisional=False,
            current_value=None,
            valid_sample_count=len(valid_history),
            missing_sample_count=missing_count + 1,
            completeness_ratio=current.completeness_ratio,
            ingestion_delay_hours=delay_hours,
            severity="LOW",
            reason=reason,
        )

    current_val = float(current.value)

    # 2. Check explicit budget breach
    budget_breach_pct: float | None = None
    is_budget_breach = False
    if cfg.budget_limit_usd is not None and cfg.budget_limit_usd > 0:
        if current_val > cfg.budget_limit_usd:
            is_budget_breach = True
            budget_breach_pct = round(
                ((current_val - cfg.budget_limit_usd) / cfg.budget_limit_usd) * 100.0, 2
            )

    # 3. Minimum historical sample requirement (unless explicit budget breach)
    if len(valid_history) < cfg.min_samples and not is_budget_breach:
        return AnomalyDetectionResult(
            workspace_id=workspace_id,
            category=category,
            classification=AnomalyClassification.INSUFFICIENT_HISTORICAL_DATA,
            is_anomaly=False,
            is_provisional=False,
            current_value=current_val,
            valid_sample_count=len(valid_history),
            missing_sample_count=missing_count,
            completeness_ratio=current.completeness_ratio,
            ingestion_delay_hours=delay_hours,
            severity="LOW",
            reason=(
                f"Only {len(valid_history)} valid historical samples available "
                f"(minimum {cfg.min_samples} required; {missing_count} missing samples excluded)."
            ),
        )

    # Compute rolling baseline statistics on valid non-missing observations
    vals = [float(p.value) for p in valid_history if p.value is not None]
    baseline_mean: float | None = round(statistics.mean(vals), 4) if vals else None
    baseline_median: float | None = round(statistics.median(vals), 4) if vals else None
    baseline_std: float | None = (
        round(statistics.stdev(vals), 4) if len(vals) >= 2 else (0.0 if vals else None)
    )

    baseline_mad: float | None = None
    if vals and baseline_median is not None:
        abs_devs = [abs(v - baseline_median) for v in vals]
        baseline_mad = round(statistics.median(abs_devs), 4)

    # Z-score
    z_score: float | None = None
    if baseline_mean is not None and baseline_std is not None:
        if baseline_std > 0:
            z_score = round((current_val - baseline_mean) / baseline_std, 4)
        elif current_val == baseline_mean:
            z_score = 0.0
        else:
            z_score = 10.0 if current_val > baseline_mean else -10.0

    # Modified Z-score using MAD: 0.6745 * (x - median) / MAD
    mad_z_score: float | None = None
    if baseline_median is not None and baseline_mad is not None:
        if baseline_mad > 0:
            mad_z_score = round(0.6745 * (current_val - baseline_median) / baseline_mad, 4)
        elif current_val == baseline_median:
            mad_z_score = 0.0
        else:
            mad_z_score = 10.0 if current_val > baseline_median else -10.0

    # Percentage deviation
    pct_deviation: float | None = None
    if baseline_mean is not None and baseline_mean != 0:
        pct_deviation = round(((current_val - baseline_mean) / baseline_mean) * 100.0, 2)

    # Day-of-week comparison
    current_dow = _ensure_utc(current.timestamp).weekday()
    dow_vals = [
        float(p.value)
        for p in valid_history
        if p.value is not None and _ensure_utc(p.timestamp).weekday() == current_dow
    ]
    dow_baseline_mean: float | None = None
    dow_pct_deviation: float | None = None
    if len(dow_vals) >= cfg.min_dow_samples:
        dow_baseline_mean = round(statistics.mean(dow_vals), 4)
        if dow_baseline_mean != 0:
            dow_pct_deviation = round(
                ((current_val - dow_baseline_mean) / dow_baseline_mean) * 100.0, 2
            )

    # Statistical anomaly check
    stat_exceeded = False
    if z_score is not None and abs(z_score) >= cfg.z_score_threshold:
        stat_exceeded = True
    if mad_z_score is not None and abs(mad_z_score) >= cfg.mad_z_score_threshold:
        stat_exceeded = True
    pct_exceeded = pct_deviation is None or abs(pct_deviation) >= cfg.pct_deviation_threshold

    statistical_anomaly = stat_exceeded and pct_exceeded
    triggered = is_budget_breach or statistical_anomaly

    # Financial impact estimation
    financial_impact_usd: float | None = None
    if is_budget_breach and cfg.budget_limit_usd is not None:
        financial_impact_usd = round(max(0.0, current_val - cfg.budget_limit_usd), 2)
    elif baseline_mean is not None:
        delta = max(0.0, current_val - baseline_mean)
        if category in (
            AnomalyMetricCategory.COST,
            AnomalyMetricCategory.MODEL_SPEND,
            AnomalyMetricCategory.BUDGET_BREACH,
        ):
            financial_impact_usd = round(delta, 2)
        elif unit_cost_usd is not None:
            financial_impact_usd = round(delta * unit_cost_usd, 2)

    if triggered:
        is_provisional = is_incomplete_window or has_ingestion_delay
        classification = (
            AnomalyClassification.PROVISIONAL_ANOMALY
            if is_provisional
            else AnomalyClassification.CONFIRMED_ANOMALY
        )
        severity = _compute_severity(
            category=category,
            z_score=z_score,
            mad_z_score=mad_z_score,
            pct_deviation=pct_deviation,
            financial_impact_usd=financial_impact_usd,
            budget_breach_pct=budget_breach_pct,
        )
        dedup_key = _build_dedup_key(workspace_id, category, resource_scope)
        title = (
            f"[{classification.value}] {category.value} anomaly on {workspace_id} ({resource_scope})"
        )
        reason = (
            f"Observed {current_val:.2f} vs baseline mean {baseline_mean} "
            f"(pct_dev={pct_deviation}%, z={z_score}, mad_z={mad_z_score}, "
            f"dow_pct_dev={dow_pct_deviation}%)."
        )
        if is_budget_breach:
            reason = (
                f"Budget breach: observed {current_val:.2f} > limit {cfg.budget_limit_usd} "
                f"(+{budget_breach_pct}%). {reason}"
            )
        alert = AlertLifecycleContract(
            alert_id=str(uuid.uuid4()),
            dedup_key=dedup_key,
            status=AlertStatus.OPEN.value,
            severity=severity,
            category=category.value,
            title=title,
            financial_impact_usd=financial_impact_usd,
            is_provisional=is_provisional,
            cooldown_until=None,
        )
        return AnomalyDetectionResult(
            workspace_id=workspace_id,
            category=category,
            classification=classification,
            is_anomaly=True,
            is_provisional=is_provisional,
            current_value=current_val,
            baseline_mean=baseline_mean,
            baseline_median=baseline_median,
            baseline_std=baseline_std,
            baseline_mad=baseline_mad,
            dow_baseline_mean=dow_baseline_mean,
            pct_deviation=pct_deviation,
            dow_pct_deviation=dow_pct_deviation,
            z_score=z_score,
            mad_z_score=mad_z_score,
            valid_sample_count=len(valid_history),
            missing_sample_count=missing_count,
            completeness_ratio=current.completeness_ratio,
            ingestion_delay_hours=delay_hours,
            severity=severity,
            financial_impact_usd=financial_impact_usd,
            reason=reason,
            alert=alert,
        )

    # No anomaly triggered — distinguish data quality states
    if has_ingestion_delay:
        classification = AnomalyClassification.INGESTION_DELAY
        reason = (
            f"Ingestion delayed by {delay_hours}h (>{cfg.max_ingestion_delay_hours}h); "
            "no anomaly detected in available observations."
        )
    elif is_incomplete_window:
        classification = AnomalyClassification.INCOMPLETE_SOURCE_WINDOW
        reason = (
            f"Source window completeness {current.completeness_ratio:.2f} is below "
            f"{cfg.completeness_threshold:.2f}; no anomaly detected so far."
        )
    else:
        classification = AnomalyClassification.NORMAL
        reason = (
            f"Observed {current_val:.2f} is within normal bounds of baseline mean {baseline_mean} "
            f"(z={z_score}, mad_z={mad_z_score})."
        )

    return AnomalyDetectionResult(
        workspace_id=workspace_id,
        category=category,
        classification=classification,
        is_anomaly=False,
        is_provisional=False,
        current_value=current_val,
        baseline_mean=baseline_mean,
        baseline_median=baseline_median,
        baseline_std=baseline_std,
        baseline_mad=baseline_mad,
        dow_baseline_mean=dow_baseline_mean,
        pct_deviation=pct_deviation,
        dow_pct_deviation=dow_pct_deviation,
        z_score=z_score,
        mad_z_score=mad_z_score,
        valid_sample_count=len(valid_history),
        missing_sample_count=missing_count,
        completeness_ratio=current.completeness_ratio,
        ingestion_delay_hours=delay_hours,
        severity="LOW",
        financial_impact_usd=None,
        reason=reason,
    )


def transition_alert_status(
    alert: AlertLifecycleContract,
    target_status: AlertStatus | str,
    *,
    cooldown_hours: int = 24,
    now: datetime | None = None,
) -> AlertLifecycleContract:
    """Validate and apply an in-memory alert lifecycle transition."""
    current = AlertStatus(alert.status)
    target = AlertStatus(target_status)
    if target not in _ALLOWED_TRANSITIONS[current]:
        raise InvalidAlertTransitionError(
            f"Invalid alert transition from {current.value} to {target.value}."
        )
    ts = _ensure_utc(now or datetime.now(UTC))
    cooldown_until = alert.cooldown_until
    if target == AlertStatus.RESOLVED:
        cooldown_until = (ts + timedelta(hours=cooldown_hours)).isoformat()
    return alert.model_copy(
        update={
            "status": target.value,
            "cooldown_until": cooldown_until,
        }
    )


class FinopsAlertLifecycleRepository:
    """PostgreSQL persistence & deduplication helper for ``FinopsAlertEventModel``."""

    @staticmethod
    def _to_contract(
        row: FinopsAlertEventModel,
        *,
        financial_impact_usd: float | None = None,
        is_provisional: bool = False,
    ) -> AlertLifecycleContract:
        return AlertLifecycleContract(
            alert_id=str(row.id),
            dedup_key=row.dedup_key,
            status=row.status,
            severity=row.severity,
            category=row.category,
            title=row.title,
            financial_impact_usd=financial_impact_usd,
            is_provisional=is_provisional,
            cooldown_until=row.cooldown_until.isoformat() if row.cooldown_until else None,
        )

    async def persist_or_deduplicate_alert(
        self,
        candidate: AlertLifecycleContract,
        *,
        workspace_id: str,
        tenant_id: str = "default",
        session: AsyncSession | None = None,
        now: datetime | None = None,
    ) -> AlertLifecycleContract:
        """Persist a new OPEN alert unless an active duplicate or active cooldown exists."""
        ts = _ensure_utc(now or datetime.now(UTC))
        if session is not None:
            return await self._persist_with_session(
                session, candidate, workspace_id=workspace_id, tenant_id=tenant_id, now=ts
            )
        factory = get_session_factory()
        async with factory() as owned_session:
            async with owned_session.begin():
                return await self._persist_with_session(
                    owned_session,
                    candidate,
                    workspace_id=workspace_id,
                    tenant_id=tenant_id,
                    now=ts,
                )

    async def _persist_with_session(
        self,
        session: AsyncSession,
        candidate: AlertLifecycleContract,
        *,
        workspace_id: str,
        tenant_id: str,
        now: datetime,
    ) -> AlertLifecycleContract:
        stmt = (
            select(FinopsAlertEventModel)
            .where(
                FinopsAlertEventModel.tenant_id == tenant_id,
                FinopsAlertEventModel.workspace_id == workspace_id,
                FinopsAlertEventModel.dedup_key == candidate.dedup_key,
            )
            .order_by(FinopsAlertEventModel.created_at.desc())
        )
        result = await session.execute(stmt)
        existing_rows = list(result.scalars().all())

        for row in existing_rows:
            if row.status in (AlertStatus.OPEN.value, AlertStatus.ACKNOWLEDGED.value):
                logger.info(
                    "finops_alert_deduplicated",
                    dedup_key=candidate.dedup_key,
                    existing_alert_id=str(row.id),
                )
                return self._to_contract(
                    row,
                    financial_impact_usd=candidate.financial_impact_usd,
                    is_provisional=candidate.is_provisional,
                )
            if row.cooldown_until is not None and _ensure_utc(row.cooldown_until) > now:
                logger.info(
                    "finops_alert_suppressed_by_cooldown",
                    dedup_key=candidate.dedup_key,
                    cooldown_until=row.cooldown_until.isoformat(),
                )
                return candidate.model_copy(
                    update={
                        "alert_id": str(row.id),
                        "status": AlertStatus.SUPPRESSED.value,
                        "cooldown_until": row.cooldown_until.isoformat(),
                    }
                )

        new_row = FinopsAlertEventModel(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            dedup_key=candidate.dedup_key,
            workspace_id=workspace_id,
            severity=candidate.severity,
            category=candidate.category,
            title=candidate.title,
            status=AlertStatus.OPEN.value,
            cooldown_until=None,
            acknowledged_by=None,
            resolved_at=None,
        )
        session.add(new_row)
        await session.flush()
        return self._to_contract(
            new_row,
            financial_impact_usd=candidate.financial_impact_usd,
            is_provisional=candidate.is_provisional,
        )

    async def acknowledge_alert(
        self,
        alert_id: uuid.UUID | str,
        *,
        acknowledged_by: str,
        tenant_id: str = "default",
        session: AsyncSession | None = None,
    ) -> AlertLifecycleContract:
        """Transition an OPEN alert to ACKNOWLEDGED in PostgreSQL."""
        parsed_id = uuid.UUID(str(alert_id))
        if session is not None:
            return await self._acknowledge_with_session(
                session, parsed_id, acknowledged_by=acknowledged_by, tenant_id=tenant_id
            )
        factory = get_session_factory()
        async with factory() as owned_session:
            async with owned_session.begin():
                return await self._acknowledge_with_session(
                    owned_session, parsed_id, acknowledged_by=acknowledged_by, tenant_id=tenant_id
                )

    async def _acknowledge_with_session(
        self,
        session: AsyncSession,
        alert_id: uuid.UUID,
        *,
        acknowledged_by: str,
        tenant_id: str,
    ) -> AlertLifecycleContract:
        stmt = select(FinopsAlertEventModel).where(
            FinopsAlertEventModel.id == alert_id,
            FinopsAlertEventModel.tenant_id == tenant_id,
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            raise LookupError(f"Alert '{alert_id}' not found for tenant '{tenant_id}'.")

        current = AlertStatus(row.status)
        if AlertStatus.ACKNOWLEDGED not in _ALLOWED_TRANSITIONS[current]:
            raise InvalidAlertTransitionError(
                f"Cannot transition alert '{alert_id}' from {current.value} to ACKNOWLEDGED."
            )
        row.status = AlertStatus.ACKNOWLEDGED.value
        row.acknowledged_by = acknowledged_by
        await session.flush()
        return self._to_contract(row)

    async def resolve_alert(
        self,
        alert_id: uuid.UUID | str,
        *,
        cooldown_hours: int = 24,
        tenant_id: str = "default",
        session: AsyncSession | None = None,
        now: datetime | None = None,
    ) -> AlertLifecycleContract:
        """Transition an OPEN or ACKNOWLEDGED alert to RESOLVED with cooldown."""
        parsed_id = uuid.UUID(str(alert_id))
        ts = _ensure_utc(now or datetime.now(UTC))
        if session is not None:
            return await self._resolve_with_session(
                session,
                parsed_id,
                cooldown_hours=cooldown_hours,
                tenant_id=tenant_id,
                now=ts,
            )
        factory = get_session_factory()
        async with factory() as owned_session:
            async with owned_session.begin():
                return await self._resolve_with_session(
                    owned_session,
                    parsed_id,
                    cooldown_hours=cooldown_hours,
                    tenant_id=tenant_id,
                    now=ts,
                )

    async def _resolve_with_session(
        self,
        session: AsyncSession,
        alert_id: uuid.UUID,
        *,
        cooldown_hours: int,
        tenant_id: str,
        now: datetime,
    ) -> AlertLifecycleContract:
        stmt = select(FinopsAlertEventModel).where(
            FinopsAlertEventModel.id == alert_id,
            FinopsAlertEventModel.tenant_id == tenant_id,
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            raise LookupError(f"Alert '{alert_id}' not found for tenant '{tenant_id}'.")

        current = AlertStatus(row.status)
        if AlertStatus.RESOLVED not in _ALLOWED_TRANSITIONS[current]:
            raise InvalidAlertTransitionError(
                f"Cannot transition alert '{alert_id}' from {current.value} to RESOLVED."
            )
        row.status = AlertStatus.RESOLVED.value
        row.resolved_at = now
        row.cooldown_until = now + timedelta(hours=cooldown_hours)
        await session.flush()
        return self._to_contract(row)
