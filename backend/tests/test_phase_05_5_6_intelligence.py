"""Unit & integration tests for Phase 05.5 Optimization Advisor & Phase 05.6 Anomaly Detection."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pydantic import SecretStr

from cloud_recommender.core.config import Settings
from cloud_recommender.db.models import FinopsAlertEventModel
from cloud_recommender.schemas.finops import (
    AlertLifecycleContract,
    FinancialCostBasis,
    RecommendationEvidenceContract,
)
from cloud_recommender.services.databricks.anomaly_detection_engine import (
    AlertStatus,
    AnomalyClassification,
    AnomalyDetectionConfig,
    AnomalyMetricCategory,
    FinopsAlertLifecycleRepository,
    InvalidAlertTransitionError,
    ObservationPoint,
    detect_metric_anomaly,
    transition_alert_status,
)
from cloud_recommender.services.databricks.optimization_rules_engine import (
    AiModelUsageMetrics,
    ComputeResourceMetrics,
    JobTelemetryMetrics,
    OptimizationEvaluationInput,
    SqlWarehouseMetrics,
    aggregate_non_overlapping_savings,
    evaluate_all_optimization_rules,
    explain_recommendation_with_groq,
)


def _mock_settings(*, llm_enabled: bool = False, api_key: str | None = None) -> Settings:
    return Settings(
        app_env="testing",
        databricks_auth_type="mock",
        databricks_llm_provider="groq",
        databricks_llm_enabled=llm_enabled,
        groq_api_key=SecretStr(api_key) if api_key else None,
        groq_base_url="https://api.groq.com/openai/v1",
        groq_model="openai/gpt-oss-120b",
    )


# ---------------------------------------------------------------------------
# Phase 05.5: Optimization Rules Engine Tests (All 11 Categories)
# ---------------------------------------------------------------------------


def test_all_eleven_optimization_rule_categories_fire_deterministically() -> None:
    """Verify all 11 rule categories produce valid RecommendationEvidenceContract outputs."""
    payload = OptimizationEvaluationInput(
        compute_resources=[
            ComputeResourceMetrics(
                resource_id="cluster-1",
                resource_name="analytics-all-purpose",
                resource_type="ALL_PURPOSE_CLUSTER",
                monthly_cost_usd=2000.0,
                avg_cpu_utilization_pct=12.0,
                peak_cpu_utilization_pct=30.0,
                avg_memory_utilization_pct=35.0,
                idle_hours_per_month=300.0,
                total_uptime_hours_per_month=720.0,
                auto_terminate_minutes=0,
                scheduled_business_hours_only=False,
                sample_days=30,
            )
        ],
        jobs=[
            JobTelemetryMetrics(
                job_id="job-1",
                job_name="daily-etl",
                monthly_cost_usd=1000.0,
                total_runs=20,
                failed_runs=6,
                retry_runs=4,
                avg_duration_minutes=90.0,
                baseline_duration_minutes=45.0,
                p95_duration_minutes=130.0,
                sla_duration_minutes=100.0,
                sample_days=30,
            )
        ],
        warehouses=[
            SqlWarehouseMetrics(
                warehouse_id="wh-1",
                warehouse_name="bi-classic-wh",
                warehouse_class="CLASSIC",
                size="Large",
                monthly_cost_usd=1500.0,
                avg_utilization_pct=18.0,
                idle_uptime_pct=40.0,
                auto_stop_minutes=45,
                total_uptime_hours_per_month=650.0,
                scheduled_business_hours_only=False,
                sample_days=30,
            )
        ],
        ai_models=[
            AiModelUsageMetrics(
                endpoint_or_model_id="ep-frontier-1",
                model_name="frontier-xl",
                model_tier="FRONTIER",
                workload_task_type="classification",
                monthly_cost_usd=3000.0,
                total_requests=1000,
                total_input_tokens=6_000_000,
                total_output_tokens=2_000_000,
                cached_input_tokens=120_000,
                repetitive_prompt_ratio=0.65,
                cost_per_1m_output_usd=30.0,
                suggested_substitute_model="mid-tier-classifier",
                substitute_cost_reduction_pct=60.0,
                sample_days=30,
            )
        ],
    )

    recs = evaluate_all_optimization_rules(payload)
    rule_ids = {r.rule_id for r in recs}

    expected_rules = {
        "OPT-IDLE-COMPUTE",
        "OPT-UNDERUTILIZED-COMPUTE",
        "OPT-OVERSIZED-COMPUTE",
        "OPT-UNNECESSARY-UPTIME",
        "OPT-EXCESSIVE-JOB-RUNTIME",
        "OPT-REPEATED-FAILED-JOBS",
        "OPT-INEFFICIENT-SQL-WAREHOUSE",
        "OPT-HIGH-COST-AI-MODELS",
        "OPT-EXCESSIVE-TOKENS",
        "OPT-LOW-CACHE-UTILIZATION",
        "OPT-MODEL-SUBSTITUTION",
    }
    assert expected_rules.issubset(rule_ids)

    for rec in recs:
        assert isinstance(rec, RecommendationEvidenceContract)
        assert rec.estimated_monthly_savings_usd is not None
        assert rec.estimated_monthly_savings_usd > 0
        assert rec.data_sufficiency == "SUFFICIENT"
        assert rec.cost_basis == FinancialCostBasis.LIST_PRICE_ESTIMATE

    sub_rec = next(r for r in recs if r.rule_id == "OPT-MODEL-SUBSTITUTION")
    assert "quality" in " ".join(sub_rec.assumptions).lower()
    assert "classification" in sub_rec.evidence.lower()
    assert sub_rec.operational_risk == "Medium"


def test_missing_cost_yields_insufficient_sufficiency_not_zero() -> None:
    """When monthly_cost_usd is None, savings must be None and sufficiency INSUFFICIENT."""
    payload = OptimizationEvaluationInput(
        compute_resources=[
            ComputeResourceMetrics(
                resource_id="cluster-unpriced",
                resource_name="unpriced-cluster",
                monthly_cost_usd=None,
                avg_cpu_utilization_pct=10.0,
                sample_days=14,
            )
        ]
    )
    recs = evaluate_all_optimization_rules(payload)
    assert len(recs) >= 1
    for rec in recs:
        assert rec.data_sufficiency == "INSUFFICIENT"
        assert rec.estimated_monthly_savings_usd is None


def test_aggregate_non_overlapping_savings_prevents_double_counting() -> None:
    """Overlapping rules in the same overlap_group take max(savings), never sum."""
    recs = [
        RecommendationEvidenceContract(
            rule_id="OPT-IDLE-COMPUTE",
            affected_resource="cluster-1",
            observation_period="30d",
            evidence="Idle",
            proposed_action="Auto-terminate",
            savings_formula="f1",
            confidence_pct=85,
            overlap_group="compute:cluster-1",
            estimated_monthly_savings_usd=700.0,
        ),
        RecommendationEvidenceContract(
            rule_id="OPT-OVERSIZED-COMPUTE",
            affected_resource="cluster-1",
            observation_period="30d",
            evidence="Oversized",
            proposed_action="Rightsize",
            savings_formula="f2",
            confidence_pct=80,
            overlap_group="compute:cluster-1",
            estimated_monthly_savings_usd=500.0,
        ),
        RecommendationEvidenceContract(
            rule_id="OPT-HIGH-COST-AI-MODELS",
            affected_resource="ep-1",
            observation_period="30d",
            evidence="High cost",
            proposed_action="Route",
            savings_formula="f3",
            confidence_pct=75,
            overlap_group="ai_model:ep-1",
            estimated_monthly_savings_usd=1050.0,
        ),
        RecommendationEvidenceContract(
            rule_id="OPT-MODEL-SUBSTITUTION",
            affected_resource="ep-1",
            observation_period="30d",
            evidence="Substitute",
            proposed_action="Swap",
            savings_formula="f4",
            confidence_pct=75,
            overlap_group="ai_model:ep-1",
            estimated_monthly_savings_usd=1800.0,
        ),
        RecommendationEvidenceContract(
            rule_id="OPT-UNDERUTILIZED-COMPUTE",
            affected_resource="cluster-unpriced",
            observation_period="30d",
            evidence="No cost",
            proposed_action="Scale down",
            savings_formula="f5",
            confidence_pct=50,
            data_sufficiency="INSUFFICIENT",
            overlap_group="compute:cluster-unpriced",
            estimated_monthly_savings_usd=None,
        ),
    ]

    summary = aggregate_non_overlapping_savings(recs)
    # Group maxes: compute:cluster-1 = 700, ai_model:ep-1 = 1800, compute:cluster-unpriced = 0
    assert summary.total_monthly_savings_usd == 2500.0
    assert summary.gross_unadjusted_savings_usd == 4050.0
    assert summary.overlap_deduction_usd == 1550.0
    assert summary.group_breakdown == {
        "ai_model:ep-1": 1800.0,
        "compute:cluster-1": 700.0,
        "compute:cluster-unpriced": 0.0,
    }
    assert set(summary.winning_rule_ids) == {"OPT-IDLE-COMPUTE", "OPT-MODEL-SUBSTITUTION"}
    assert summary.insufficient_data_count == 1


@pytest.mark.asyncio
async def test_explain_recommendation_with_groq_fallback_and_grounding() -> None:
    """Verify deterministic fallback when Groq is unconfigured or invents numbers."""
    rec = RecommendationEvidenceContract(
        rule_id="OPT-IDLE-COMPUTE",
        affected_resource="cluster-1",
        observation_period="30d",
        evidence="Cluster idle 50% of month.",
        proposed_action="Enable 15m auto-termination.",
        savings_formula="monthly_cost_usd * 0.50 * 0.85",
        confidence_pct=85,
        overlap_group="compute:cluster-1",
        estimated_monthly_savings_usd=850.0,
    )

    # 1. Unconfigured Groq -> deterministic fallback
    res_unconfigured = await explain_recommendation_with_groq(rec, settings=_mock_settings())
    assert res_unconfigured.source == "deterministic_fallback"
    assert "$850.00" in res_unconfigured.summary
    assert res_unconfigured.validated_savings_usd == 850.0

    # 2. Mocked Groq with grounded response -> source="groq"
    grounded_transport = httpx.MockTransport(
        lambda _request: httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "Enable 15m auto-termination on cluster-1 to save $850.00/month."
                        }
                    }
                ]
            },
        )
    )
    async with httpx.AsyncClient(transport=grounded_transport) as client:
        res_groq = await explain_recommendation_with_groq(
            rec,
            settings=_mock_settings(llm_enabled=True, api_key="gsk_test_key_1234567890"),
            http_client=client,
        )
    assert res_groq.source == "groq"
    assert "$850.00" in res_groq.summary

    # 3. Mocked Groq inventing an ungrounded dollar figure -> rejected, falls back
    hallucinated_transport = httpx.MockTransport(
        lambda _request: httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": "You will save $99,999.00 per month immediately."}}
                ]
            },
        )
    )
    async with httpx.AsyncClient(transport=hallucinated_transport) as client:
        res_fallback = await explain_recommendation_with_groq(
            rec,
            settings=_mock_settings(llm_enabled=True, api_key="gsk_test_key_1234567890"),
            http_client=client,
        )
    assert res_fallback.source == "deterministic_fallback"
    assert "ungrounded" in (res_fallback.fallback_reason or "").lower()
    assert "$850.00" in res_fallback.summary


# ---------------------------------------------------------------------------
# Phase 05.6: Statistical Anomaly Detection & Alert Lifecycle Tests
# ---------------------------------------------------------------------------


def _build_daily_history(
    values: list[float | None],
    *,
    end_date: datetime,
    ingested_at: datetime | None = None,
) -> list[ObservationPoint]:
    points: list[ObservationPoint] = []
    n = len(values)
    for idx, val in enumerate(values):
        ts = end_date - timedelta(days=(n - idx))
        points.append(
            ObservationPoint(
                timestamp=ts,
                value=val,
                is_missing=val is None,
                completeness_ratio=1.0,
                ingested_at=ingested_at or end_date,
            )
        )
    return points


@pytest.mark.parametrize(
    "category",
    [
        AnomalyMetricCategory.COST,
        AnomalyMetricCategory.DBU,
        AnomalyMetricCategory.TOKEN,
        AnomalyMetricCategory.MODEL_SPEND,
        AnomalyMetricCategory.RESOURCE_UTILIZATION,
    ],
)
def test_confirmed_anomaly_across_metric_categories(category: AnomalyMetricCategory) -> None:
    """Verify MAD/Z-score/% deviation triggers CONFIRMED_ANOMALY across all metric categories."""
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    # 21 days (3 weeks) of stable baseline ~100 so std, MAD, and >=3 same-DOW samples exist
    hist_vals: list[float | None] = [
        98.0,
        102.0,
        100.0,
        99.0,
        101.0,
        100.0,
        103.0,
        97.0,
        101.0,
        99.0,
        100.0,
        102.0,
        98.0,
        100.0,
        99.0,
        101.0,
        100.0,
        98.0,
        102.0,
        100.0,
        101.0,
    ]
    history = _build_daily_history(hist_vals, end_date=now, ingested_at=now - timedelta(hours=1))
    current = ObservationPoint(
        timestamp=now,
        value=250.0,
        completeness_ratio=1.0,
        ingested_at=now - timedelta(hours=1),
    )

    result = detect_metric_anomaly(
        workspace_id="ws-1",
        category=category,
        history=history,
        current=current,
        reference_time=now,
        unit_cost_usd=0.5,
    )

    assert result.classification == AnomalyClassification.CONFIRMED_ANOMALY
    assert result.is_anomaly is True
    assert result.is_provisional is False
    assert result.z_score is not None and result.z_score > 10.0
    assert result.mad_z_score is not None and result.mad_z_score > 10.0
    assert result.pct_deviation is not None and result.pct_deviation >= 140.0
    assert result.dow_baseline_mean is not None
    assert result.alert is not None
    assert result.alert.status == "OPEN"
    assert result.alert.severity in {"HIGH", "CRITICAL"}


def test_budget_breach_detection() -> None:
    """Verify explicit BUDGET_BREACH triggers even on small history."""
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    history = _build_daily_history([400.0, 420.0, 410.0], end_date=now)
    current = ObservationPoint(timestamp=now, value=650.0, ingested_at=now)
    cfg = AnomalyDetectionConfig(budget_limit_usd=500.0)

    result = detect_metric_anomaly(
        workspace_id="ws-budget",
        category=AnomalyMetricCategory.BUDGET_BREACH,
        history=history,
        current=current,
        config=cfg,
        reference_time=now,
    )

    assert result.classification == AnomalyClassification.CONFIRMED_ANOMALY
    assert result.is_anomaly is True
    assert result.financial_impact_usd == 150.0
    assert result.severity == "CRITICAL"


def test_missing_data_never_classified_as_zero_and_quality_states_separated() -> None:
    """Missing observations must never become 0.0; provisional/incomplete/delayed/insufficient separated."""
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    # History contains missing windows (None) — must be excluded from baseline mean!
    hist_with_missing: list[float | None] = [
        100.0,
        None,
        100.0,
        None,
        100.0,
        100.0,
        100.0,
        100.0,
        100.0,
        None,
    ]
    history = _build_daily_history(hist_with_missing, end_date=now)

    # 1. Current observation is missing -> MISSING_DATA (never 0.0)
    res_missing = detect_metric_anomaly(
        workspace_id="ws-1",
        category=AnomalyMetricCategory.COST,
        history=history,
        current=ObservationPoint(timestamp=now, value=None, is_missing=True, ingested_at=now),
        reference_time=now,
    )
    assert res_missing.classification == AnomalyClassification.MISSING_DATA
    assert res_missing.is_anomaly is False
    assert res_missing.current_value is None

    # 2. Normal current value (100.0) with missing history excluded -> baseline_mean == 100.0, NOT 70.0!
    res_normal = detect_metric_anomaly(
        workspace_id="ws-1",
        category=AnomalyMetricCategory.COST,
        history=history,
        current=ObservationPoint(timestamp=now, value=100.0, ingested_at=now),
        reference_time=now,
    )
    assert res_normal.classification == AnomalyClassification.NORMAL
    assert res_normal.baseline_mean == 100.0
    assert res_normal.valid_sample_count == 7
    assert res_normal.missing_sample_count == 3

    # 3. Incomplete source window with spike -> PROVISIONAL_ANOMALY
    res_provisional = detect_metric_anomaly(
        workspace_id="ws-1",
        category=AnomalyMetricCategory.COST,
        history=history,
        current=ObservationPoint(
            timestamp=now, value=250.0, completeness_ratio=0.5, ingested_at=now
        ),
        reference_time=now,
    )
    assert res_provisional.classification == AnomalyClassification.PROVISIONAL_ANOMALY
    assert res_provisional.is_provisional is True
    assert res_provisional.alert is not None
    assert res_provisional.alert.is_provisional is True

    # 4. Incomplete source window without spike -> INCOMPLETE_SOURCE_WINDOW
    res_incomplete = detect_metric_anomaly(
        workspace_id="ws-1",
        category=AnomalyMetricCategory.COST,
        history=history,
        current=ObservationPoint(
            timestamp=now, value=100.0, completeness_ratio=0.5, ingested_at=now
        ),
        reference_time=now,
    )
    assert res_incomplete.classification == AnomalyClassification.INCOMPLETE_SOURCE_WINDOW
    assert res_incomplete.is_anomaly is False

    # 5. Ingestion delay without spike -> INGESTION_DELAY
    res_delayed = detect_metric_anomaly(
        workspace_id="ws-1",
        category=AnomalyMetricCategory.COST,
        history=history,
        current=ObservationPoint(timestamp=now, value=100.0, ingested_at=now - timedelta(hours=12)),
        reference_time=now,
    )
    assert res_delayed.classification == AnomalyClassification.INGESTION_DELAY
    assert res_delayed.is_anomaly is False

    # 6. Insufficient historical data -> INSUFFICIENT_HISTORICAL_DATA
    short_history = _build_daily_history([100.0, 102.0, None], end_date=now)
    res_insufficient = detect_metric_anomaly(
        workspace_id="ws-1",
        category=AnomalyMetricCategory.COST,
        history=short_history,
        current=ObservationPoint(timestamp=now, value=250.0, ingested_at=now),
        reference_time=now,
    )
    assert res_insufficient.classification == AnomalyClassification.INSUFFICIENT_HISTORICAL_DATA
    assert res_insufficient.is_anomaly is False


def test_in_memory_alert_lifecycle_transitions() -> None:
    """Verify OPEN -> ACKNOWLEDGED -> RESOLVED and invalid transition rejection."""
    alert = AlertLifecycleContract(
        alert_id=str(uuid.uuid4()),
        dedup_key="ws-1:COST:workspace",
        status="OPEN",
        severity="HIGH",
        category="COST",
        title="Cost spike",
    )
    ack = transition_alert_status(alert, AlertStatus.ACKNOWLEDGED)
    assert ack.status == "ACKNOWLEDGED"

    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    resolved = transition_alert_status(ack, AlertStatus.RESOLVED, cooldown_hours=24, now=now)
    assert resolved.status == "RESOLVED"
    assert resolved.cooldown_until is not None

    with pytest.raises(InvalidAlertTransitionError):
        transition_alert_status(resolved, AlertStatus.ACKNOWLEDGED)


@pytest.mark.asyncio
async def test_alert_lifecycle_postgresql_persistence_dedup_and_cooldown() -> None:
    """Verify FinopsAlertLifecycleRepository handles create, dedup, cooldown, ack, and resolve."""
    repo = FinopsAlertLifecycleRepository()
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    candidate = AlertLifecycleContract(
        alert_id=str(uuid.uuid4()),
        dedup_key="ws-1:COST:workspace",
        status="OPEN",
        severity="HIGH",
        category="COST",
        title="Cost spike on ws-1",
        financial_impact_usd=450.0,
    )

    # 1. Create new OPEN alert when none exists
    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    empty_result = MagicMock()
    empty_result.scalars.return_value.all.return_value = []
    mock_session.execute = AsyncMock(return_value=empty_result)

    created = await repo.persist_or_deduplicate_alert(
        candidate, workspace_id="ws-1", session=mock_session, now=now
    )
    assert created.status == "OPEN"
    assert mock_session.add.called

    # 2. Deduplicate when OPEN alert already exists
    existing_open = FinopsAlertEventModel(
        id=uuid.uuid4(),
        tenant_id="default",
        dedup_key="ws-1:COST:workspace",
        workspace_id="ws-1",
        severity="HIGH",
        category="COST",
        title="Cost spike on ws-1",
        status="OPEN",
    )
    open_result = MagicMock()
    open_result.scalars.return_value.all.return_value = [existing_open]
    mock_session.execute = AsyncMock(return_value=open_result)
    mock_session.add.reset_mock()

    deduped = await repo.persist_or_deduplicate_alert(
        candidate, workspace_id="ws-1", session=mock_session, now=now
    )
    assert deduped.alert_id == str(existing_open.id)
    assert deduped.status == "OPEN"
    assert not mock_session.add.called

    # 3. Suppress when RESOLVED alert is still in cooldown
    existing_cooldown = FinopsAlertEventModel(
        id=uuid.uuid4(),
        tenant_id="default",
        dedup_key="ws-1:COST:workspace",
        workspace_id="ws-1",
        severity="HIGH",
        category="COST",
        title="Cost spike on ws-1",
        status="RESOLVED",
        cooldown_until=now + timedelta(hours=12),
    )
    cooldown_result = MagicMock()
    cooldown_result.scalars.return_value.all.return_value = [existing_cooldown]
    mock_session.execute = AsyncMock(return_value=cooldown_result)

    suppressed = await repo.persist_or_deduplicate_alert(
        candidate, workspace_id="ws-1", session=mock_session, now=now
    )
    assert suppressed.status == "SUPPRESSED"
    assert not mock_session.add.called

    # 4. Acknowledge OPEN -> ACKNOWLEDGED and Resolve ACKNOWLEDGED -> RESOLVED
    ack_result = MagicMock()
    ack_result.scalar_one_or_none.return_value = existing_open
    mock_session.execute = AsyncMock(return_value=ack_result)

    acked = await repo.acknowledge_alert(
        existing_open.id, acknowledged_by="finops-lead@company.com", session=mock_session
    )
    assert acked.status == "ACKNOWLEDGED"
    assert existing_open.acknowledged_by == "finops-lead@company.com"

    resolved = await repo.resolve_alert(
        existing_open.id, cooldown_hours=24, session=mock_session, now=now
    )
    assert resolved.status == "RESOLVED"
    assert existing_open.resolved_at == now
    assert resolved.cooldown_until is not None
