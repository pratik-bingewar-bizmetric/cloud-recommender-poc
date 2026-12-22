"""Deterministic FinOps Optimization Rules Engine for Azure Databricks (Phase 05.5).

Covers 11 deterministic rule categories:
1. Idle compute (OPT-IDLE-COMPUTE)
2. Underutilized compute (OPT-UNDERUTILIZED-COMPUTE)
3. Oversized compute (OPT-OVERSIZED-COMPUTE)
4. Excessive job runtime (OPT-EXCESSIVE-JOB-RUNTIME)
5. Repeated failed jobs (OPT-REPEATED-FAILED-JOBS)
6. Inefficient SQL warehouse usage (OPT-INEFFICIENT-SQL-WAREHOUSE)
7. Unnecessary resource uptime (OPT-UNNECESSARY-UPTIME)
8. High-cost AI models (OPT-HIGH-COST-AI-MODELS)
9. Excessive input/output tokens (OPT-EXCESSIVE-TOKENS)
10. Low cache utilization (OPT-LOW-CACHE-UTILIZATION)
11. Suitable model substitution (OPT-MODEL-SUBSTITUTION)

All recommendations conform to ``RecommendationEvidenceContract`` from
``cloud_recommender.schemas.finops``. Overlapping recommendations share an
``overlap_group`` and are aggregated via ``aggregate_non_overlapping_savings``
so savings are never double-counted.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

import httpx
import structlog
from pydantic import BaseModel, Field

from cloud_recommender.core.config import Settings
from cloud_recommender.schemas.finops import (
    FinancialCostBasis,
    RecommendationEvidenceContract,
)
from cloud_recommender.services.databricks.groq_provider import (
    GroqOptimizationProvider,
    _build_tls_context,
    redact_secrets,
)

logger = structlog.get_logger(__name__)

_SUITABLE_SUBSTITUTION_TASKS: frozenset[str] = frozenset(
    {
        "classification",
        "extraction",
        "entity_extraction",
        "summarization",
        "routing",
        "tagging",
        "sentiment",
    }
)

_DOLLAR_PATTERN = re.compile(r"\$\s*([0-9][0-9,]*(?:\.[0-9]+)?)")


class ComputeResourceMetrics(BaseModel):
    """Input telemetry for an all-purpose or job compute cluster."""

    resource_id: str
    resource_name: str
    resource_type: str = "ALL_PURPOSE_CLUSTER"
    observation_period: str = "30d"
    monthly_cost_usd: float | None = None
    cost_basis: FinancialCostBasis = FinancialCostBasis.LIST_PRICE_ESTIMATE
    avg_cpu_utilization_pct: float | None = None
    peak_cpu_utilization_pct: float | None = None
    avg_memory_utilization_pct: float | None = None
    idle_hours_per_month: float | None = None
    total_uptime_hours_per_month: float | None = None
    auto_terminate_minutes: int | None = None
    scheduled_business_hours_only: bool = False
    current_node_count: int | None = None
    sample_days: int = 30


class JobTelemetryMetrics(BaseModel):
    """Input telemetry for a Databricks job."""

    job_id: str
    job_name: str
    observation_period: str = "30d"
    monthly_cost_usd: float | None = None
    cost_basis: FinancialCostBasis = FinancialCostBasis.LIST_PRICE_ESTIMATE
    total_runs: int = 0
    failed_runs: int = 0
    retry_runs: int = 0
    avg_duration_minutes: float | None = None
    baseline_duration_minutes: float | None = None
    p95_duration_minutes: float | None = None
    sla_duration_minutes: float | None = None
    sample_days: int = 30


class SqlWarehouseMetrics(BaseModel):
    """Input telemetry for a Databricks SQL warehouse."""

    warehouse_id: str
    warehouse_name: str
    warehouse_class: str = "CLASSIC"
    size: str = "Medium"
    observation_period: str = "30d"
    monthly_cost_usd: float | None = None
    cost_basis: FinancialCostBasis = FinancialCostBasis.LIST_PRICE_ESTIMATE
    avg_utilization_pct: float | None = None
    peak_concurrency: int | None = None
    auto_stop_minutes: int | None = None
    idle_uptime_pct: float | None = None
    total_uptime_hours_per_month: float | None = None
    scheduled_business_hours_only: bool = False
    sample_days: int = 30


class AiModelUsageMetrics(BaseModel):
    """Input telemetry for an AI / Foundation Model endpoint."""

    endpoint_or_model_id: str
    model_name: str
    model_tier: str = "FRONTIER"
    workload_task_type: str = "general"
    observation_period: str = "30d"
    monthly_cost_usd: float | None = None
    cost_basis: FinancialCostBasis = FinancialCostBasis.LIST_PRICE_ESTIMATE
    total_requests: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    cached_input_tokens: int = 0
    avg_input_tokens_per_request: float | None = None
    avg_output_tokens_per_request: float | None = None
    cache_hit_rate_pct: float | None = None
    repetitive_prompt_ratio: float | None = None
    cost_per_1m_input_usd: float | None = None
    cost_per_1m_output_usd: float | None = None
    suggested_substitute_model: str | None = None
    substitute_cost_reduction_pct: float = 55.0
    sample_days: int = 30


class OptimizationEvaluationInput(BaseModel):
    """Unified input bundle for deterministic optimization rule evaluation."""

    compute_resources: list[ComputeResourceMetrics] = Field(default_factory=list)
    jobs: list[JobTelemetryMetrics] = Field(default_factory=list)
    warehouses: list[SqlWarehouseMetrics] = Field(default_factory=list)
    ai_models: list[AiModelUsageMetrics] = Field(default_factory=list)


class NonOverlappingSavingsSummary(BaseModel):
    """Aggregated savings summary after deduplicating overlapping recommendations."""

    total_monthly_savings_usd: float
    gross_unadjusted_savings_usd: float
    overlap_deduction_usd: float
    group_breakdown: dict[str, float] = Field(default_factory=dict)
    winning_rule_ids: list[str] = Field(default_factory=list)
    recommendation_count: int = 0
    insufficient_data_count: int = 0


class NarrativeExplanation(BaseModel):
    """Validated explanation for a deterministic optimization recommendation."""

    rule_id: str
    affected_resource: str
    summary: str
    source: str  # "deterministic_fallback" | "groq"
    model: str | None = None
    fallback_reason: str | None = None
    validated_savings_usd: float | None = None


def _sufficiency_for_cost_and_days(
    monthly_cost_usd: float | None, sample_days: int, min_days: int = 7
) -> str:
    if monthly_cost_usd is None:
        return "INSUFFICIENT"
    if sample_days < min_days:
        return "PARTIAL"
    return "SUFFICIENT"


def _round_savings(value: float | None) -> float | None:
    if value is None:
        return None
    return round(max(0.0, value), 2)


def evaluate_compute_rules(
    resources: Sequence[ComputeResourceMetrics],
) -> list[RecommendationEvidenceContract]:
    """Evaluate compute rules: idle, underutilized, oversized, and unnecessary uptime."""
    recs: list[RecommendationEvidenceContract] = []
    for r in resources:
        group = f"compute:{r.resource_id}"
        sufficiency = _sufficiency_for_cost_and_days(r.monthly_cost_usd, r.sample_days)

        # 1. Idle compute
        total_uptime = r.total_uptime_hours_per_month or 730.0
        idle_hrs = r.idle_hours_per_month or 0.0
        idle_ratio = min(1.0, idle_hrs / max(total_uptime, 1.0))
        if idle_hrs >= 40.0 or (idle_ratio >= 0.25 and idle_hrs > 0):
            savings = (
                _round_savings(r.monthly_cost_usd * idle_ratio * 0.85)
                if r.monthly_cost_usd is not None
                else None
            )
            recs.append(
                RecommendationEvidenceContract(
                    rule_id="OPT-IDLE-COMPUTE",
                    affected_resource=r.resource_id,
                    observation_period=r.observation_period,
                    evidence=(
                        f"Cluster '{r.resource_name}' recorded {idle_hrs:.1f} idle hours "
                        f"out of {total_uptime:.1f} uptime hours ({idle_ratio * 100:.1f}% idle)."
                    ),
                    cost_basis=r.cost_basis,
                    proposed_action="Enable aggressive idle auto-termination (15 min) or migrate scheduled workloads to job clusters.",
                    savings_formula="monthly_cost_usd * (idle_hours / total_uptime_hours) * 0.85",
                    assumptions=[
                        "85% of observed idle runtime is recoverable without impacting active jobs",
                        "Cold-start latency of 2-4 minutes is acceptable for ad-hoc sessions",
                    ],
                    confidence_pct=85 if sufficiency == "SUFFICIENT" else 60,
                    operational_risk="Low",
                    data_sufficiency=sufficiency,
                    overlap_group=group,
                    estimated_monthly_savings_usd=savings,
                )
            )

        # 2. Underutilized compute
        if r.avg_cpu_utilization_pct is not None and r.avg_cpu_utilization_pct < 25.0:
            reduction_factor = min(0.50, max(0.15, (35.0 - r.avg_cpu_utilization_pct) / 100.0))
            savings = (
                _round_savings(r.monthly_cost_usd * reduction_factor)
                if r.monthly_cost_usd is not None
                else None
            )
            recs.append(
                RecommendationEvidenceContract(
                    rule_id="OPT-UNDERUTILIZED-COMPUTE",
                    affected_resource=r.resource_id,
                    observation_period=r.observation_period,
                    evidence=(
                        f"Cluster '{r.resource_name}' averaged {r.avg_cpu_utilization_pct:.1f}% CPU utilization "
                        f"over {r.sample_days} days (below 25% threshold)."
                    ),
                    cost_basis=r.cost_basis,
                    proposed_action="Enable autoscaling with lower min_workers or consolidate underutilized workloads onto shared pools.",
                    savings_formula=f"monthly_cost_usd * {reduction_factor:.2f}",
                    assumptions=[
                        "Workload concurrency allows worker count reduction without SLA breach",
                        "Autoscaling scale-down cooldown is configured",
                    ],
                    confidence_pct=80 if sufficiency == "SUFFICIENT" else 55,
                    operational_risk="Low",
                    data_sufficiency=sufficiency,
                    overlap_group=group,
                    estimated_monthly_savings_usd=savings,
                )
            )

        # 3. Oversized compute
        if r.peak_cpu_utilization_pct is not None and r.peak_cpu_utilization_pct < 45.0:
            savings = (
                _round_savings(r.monthly_cost_usd * 0.35)
                if r.monthly_cost_usd is not None
                else None
            )
            mem_note = (
                f", peak/avg memory {r.avg_memory_utilization_pct:.1f}%"
                if r.avg_memory_utilization_pct is not None
                else ""
            )
            recs.append(
                RecommendationEvidenceContract(
                    rule_id="OPT-OVERSIZED-COMPUTE",
                    affected_resource=r.resource_id,
                    observation_period=r.observation_period,
                    evidence=(
                        f"Cluster '{r.resource_name}' peak CPU utilization was {r.peak_cpu_utilization_pct:.1f}% "
                        f"(below 45% headroom threshold{mem_note})."
                    ),
                    cost_basis=r.cost_basis,
                    proposed_action="Rightsize node VM family one tier down or reduce max_workers by ~35%.",
                    savings_formula="monthly_cost_usd * 0.35",
                    assumptions=[
                        "35% capacity reduction preserves >=20% peak headroom",
                        "Memory footprint fits smaller instance family",
                    ],
                    confidence_pct=82 if sufficiency == "SUFFICIENT" else 58,
                    operational_risk="Medium",
                    data_sufficiency=sufficiency,
                    overlap_group=group,
                    estimated_monthly_savings_usd=savings,
                )
            )

        # 7. Unnecessary resource uptime (compute)
        auto_term_missing = (
            r.auto_terminate_minutes is None
            or r.auto_terminate_minutes == 0
            or r.auto_terminate_minutes > 60
        )
        always_on = (
            r.total_uptime_hours_per_month or 0.0
        ) >= 500.0 and not r.scheduled_business_hours_only
        if (r.resource_type.upper() == "ALL_PURPOSE_CLUSTER" and auto_term_missing) or always_on:
            savings = (
                _round_savings(r.monthly_cost_usd * 0.40)
                if r.monthly_cost_usd is not None
                else None
            )
            recs.append(
                RecommendationEvidenceContract(
                    rule_id="OPT-UNNECESSARY-UPTIME",
                    affected_resource=r.resource_id,
                    observation_period=r.observation_period,
                    evidence=(
                        f"Cluster '{r.resource_name}' ({r.resource_type}) has auto_terminate_minutes="
                        f"{r.auto_terminate_minutes} and uptime={r.total_uptime_hours_per_month or 'unknown'}h/mo "
                        "without off-hours scheduling."
                    ),
                    cost_basis=r.cost_basis,
                    proposed_action="Enforce auto-termination <= 30 minutes and schedule off-hours/weekend shutdown.",
                    savings_formula="monthly_cost_usd * 0.40",
                    assumptions=[
                        "Off-hours/weekend window accounts for ~40% of continuous uptime",
                        "No 24/7 streaming requirement on this cluster",
                    ],
                    confidence_pct=88 if sufficiency == "SUFFICIENT" else 62,
                    operational_risk="Low",
                    data_sufficiency=sufficiency,
                    overlap_group=group,
                    estimated_monthly_savings_usd=savings,
                )
            )
    return recs


def evaluate_job_rules(
    jobs: Sequence[JobTelemetryMetrics],
) -> list[RecommendationEvidenceContract]:
    """Evaluate job rules: excessive job runtime and repeated failed jobs."""
    recs: list[RecommendationEvidenceContract] = []
    for j in jobs:
        group = f"job:{j.job_id}"
        sufficiency = _sufficiency_for_cost_and_days(j.monthly_cost_usd, j.sample_days)

        # 4. Excessive job runtime
        avg_dur = j.avg_duration_minutes
        base_dur = j.baseline_duration_minutes
        sla_breach = (
            j.p95_duration_minutes is not None
            and j.sla_duration_minutes is not None
            and j.p95_duration_minutes > j.sla_duration_minutes
        )
        regression = (
            avg_dur is not None
            and base_dur is not None
            and base_dur > 0
            and avg_dur > base_dur * 1.35
        )
        long_running = avg_dur is not None and avg_dur >= 120.0 and j.total_runs >= 3
        if regression or sla_breach or long_running:
            if regression and avg_dur is not None and base_dur is not None:
                excess_ratio = (avg_dur - base_dur) / avg_dur
                factor = min(0.45, max(0.15, excess_ratio * 0.5))
                formula = f"monthly_cost_usd * min(0.45, ((avg_dur - base_dur) / avg_dur) * 0.5) [factor={factor:.2f}]"
            else:
                factor = 0.25
                formula = "monthly_cost_usd * 0.25"
            savings = (
                _round_savings(j.monthly_cost_usd * factor)
                if j.monthly_cost_usd is not None
                else None
            )
            recs.append(
                RecommendationEvidenceContract(
                    rule_id="OPT-EXCESSIVE-JOB-RUNTIME",
                    affected_resource=j.job_id,
                    observation_period=j.observation_period,
                    evidence=(
                        f"Job '{j.job_name}' avg_duration={avg_dur}m, baseline={base_dur}m, "
                        f"p95={j.p95_duration_minutes}m, sla={j.sla_duration_minutes}m across {j.total_runs} runs."
                    ),
                    cost_basis=j.cost_basis,
                    proposed_action="Profile Spark stages for data skew/shuffle bottlenecks, enable Photon or AQE, and optimize partition pruning.",
                    savings_formula=formula,
                    assumptions=[
                        "Compute cost scales linearly with job wall-clock duration",
                        "Partition/shuffle tuning recovers excess runtime without extra nodes",
                    ],
                    confidence_pct=78 if sufficiency == "SUFFICIENT" else 55,
                    operational_risk="Medium",
                    data_sufficiency=sufficiency,
                    overlap_group=group,
                    estimated_monthly_savings_usd=savings,
                )
            )

        # 5. Repeated failed jobs
        if j.total_runs >= 5:
            failure_rate = j.failed_runs / j.total_runs
            if failure_rate >= 0.15 or j.failed_runs >= 3:
                waste_ratio = min(0.80, (j.failed_runs + j.retry_runs * 0.5) / j.total_runs)
                savings = (
                    _round_savings(j.monthly_cost_usd * waste_ratio)
                    if j.monthly_cost_usd is not None
                    else None
                )
                recs.append(
                    RecommendationEvidenceContract(
                        rule_id="OPT-REPEATED-FAILED-JOBS",
                        affected_resource=j.job_id,
                        observation_period=j.observation_period,
                        evidence=(
                            f"Job '{j.job_name}' failed {j.failed_runs}/{j.total_runs} runs "
                            f"({failure_rate * 100:.1f}% failure rate, {j.retry_runs} retries)."
                        ),
                        cost_basis=j.cost_basis,
                        proposed_action="Remediate root-cause exceptions, add pre-flight schema/data checks, and cap automatic retries.",
                        savings_formula="monthly_cost_usd * min(0.80, (failed_runs + 0.5 * retry_runs) / total_runs)",
                        assumptions=[
                            "Failed runs consume comparable DBU/hour before failing",
                            "Pre-flight validation prevents wasted downstream compute",
                        ],
                        confidence_pct=86 if sufficiency == "SUFFICIENT" else 60,
                        operational_risk="Low",
                        data_sufficiency=sufficiency,
                        overlap_group=group,
                        estimated_monthly_savings_usd=savings,
                    )
                )
    return recs


def evaluate_warehouse_rules(
    warehouses: Sequence[SqlWarehouseMetrics],
) -> list[RecommendationEvidenceContract]:
    """Evaluate SQL warehouse rules: inefficient SQL warehouse usage & unnecessary uptime."""
    recs: list[RecommendationEvidenceContract] = []
    for w in warehouses:
        group = f"warehouse:{w.warehouse_id}"
        sufficiency = _sufficiency_for_cost_and_days(w.monthly_cost_usd, w.sample_days)

        low_util = w.avg_utilization_pct is not None and w.avg_utilization_pct < 30.0
        classic_idle = w.warehouse_class.upper() == "CLASSIC" and (w.idle_uptime_pct or 0.0) >= 20.0
        high_auto_stop = w.auto_stop_minutes is not None and w.auto_stop_minutes > 15

        # 6. Inefficient SQL warehouse usage
        if low_util or classic_idle or high_auto_stop:
            savings = (
                _round_savings(w.monthly_cost_usd * 0.30)
                if w.monthly_cost_usd is not None
                else None
            )
            recs.append(
                RecommendationEvidenceContract(
                    rule_id="OPT-INEFFICIENT-SQL-WAREHOUSE",
                    affected_resource=w.warehouse_id,
                    observation_period=w.observation_period,
                    evidence=(
                        f"SQL Warehouse '{w.warehouse_name}' (class={w.warehouse_class}, size={w.size}) "
                        f"avg_utilization={w.avg_utilization_pct}%, idle_uptime={w.idle_uptime_pct}%, "
                        f"auto_stop={w.auto_stop_minutes}m."
                    ),
                    cost_basis=w.cost_basis,
                    proposed_action="Rightsize warehouse T-shirt size, set auto-stop <= 10 min, or migrate intermittent BI queries to Serverless SQL.",
                    savings_formula="monthly_cost_usd * 0.30",
                    assumptions=[
                        "Query p95 latency remains within BI SLA after downsizing or serverless migration",
                        "Auto-stop of 10 minutes eliminates warm-idle billing",
                    ],
                    confidence_pct=84 if sufficiency == "SUFFICIENT" else 60,
                    operational_risk="Low",
                    data_sufficiency=sufficiency,
                    overlap_group=group,
                    estimated_monthly_savings_usd=savings,
                )
            )

        # 7. Unnecessary uptime on warehouse
        if (
            w.total_uptime_hours_per_month is not None
            and w.total_uptime_hours_per_month >= 500.0
            and not w.scheduled_business_hours_only
        ):
            savings = (
                _round_savings(w.monthly_cost_usd * 0.40)
                if w.monthly_cost_usd is not None
                else None
            )
            recs.append(
                RecommendationEvidenceContract(
                    rule_id="OPT-UNNECESSARY-UPTIME",
                    affected_resource=w.warehouse_id,
                    observation_period=w.observation_period,
                    evidence=(
                        f"SQL Warehouse '{w.warehouse_name}' ran {w.total_uptime_hours_per_month:.1f}h/mo "
                        "without business-hours scheduling."
                    ),
                    cost_basis=w.cost_basis,
                    proposed_action="Enable auto-stop <= 10 min and disable keep-alive polling dashboards during off-hours.",
                    savings_formula="monthly_cost_usd * 0.40",
                    assumptions=[
                        "Background dashboard refreshes can be paused outside business hours",
                    ],
                    confidence_pct=82 if sufficiency == "SUFFICIENT" else 58,
                    operational_risk="Low",
                    data_sufficiency=sufficiency,
                    overlap_group=group,
                    estimated_monthly_savings_usd=savings,
                )
            )
    return recs


def evaluate_ai_model_rules(
    models: Sequence[AiModelUsageMetrics],
) -> list[RecommendationEvidenceContract]:
    """Evaluate AI/LLM rules: high-cost models, excessive tokens, low cache, and model substitution."""
    recs: list[RecommendationEvidenceContract] = []
    for m in models:
        sufficiency = _sufficiency_for_cost_and_days(m.monthly_cost_usd, m.sample_days)

        # 8. High-cost AI models
        high_spend_frontier = (
            m.model_tier.upper() == "FRONTIER" and (m.monthly_cost_usd or 0.0) >= 500.0
        )
        expensive_rate = m.cost_per_1m_output_usd is not None and m.cost_per_1m_output_usd >= 15.0
        if high_spend_frontier or expensive_rate:
            savings = (
                _round_savings(m.monthly_cost_usd * 0.35)
                if m.monthly_cost_usd is not None
                else None
            )
            recs.append(
                RecommendationEvidenceContract(
                    rule_id="OPT-HIGH-COST-AI-MODELS",
                    affected_resource=m.endpoint_or_model_id,
                    observation_period=m.observation_period,
                    evidence=(
                        f"Model '{m.model_name}' (tier={m.model_tier}) incurred "
                        f"${m.monthly_cost_usd or 0.0:.2f}/mo "
                        f"(output_rate=${m.cost_per_1m_output_usd or 'N/A'}/1M tokens)."
                    ),
                    cost_basis=m.cost_basis,
                    proposed_action="Implement complexity-based model routing to offload routine requests to lower-cost models.",
                    savings_formula="monthly_cost_usd * 0.35",
                    assumptions=[
                        "~50% of traffic is routine and can be routed to a mid-tier model at ~70% lower token cost",
                    ],
                    confidence_pct=76 if sufficiency == "SUFFICIENT" else 55,
                    operational_risk="Medium",
                    data_sufficiency=sufficiency,
                    overlap_group=f"ai_model:{m.endpoint_or_model_id}",
                    estimated_monthly_savings_usd=savings,
                )
            )

        # 9. Excessive input/output tokens
        avg_in = m.avg_input_tokens_per_request
        if avg_in is None and m.total_requests > 0:
            avg_in = m.total_input_tokens / m.total_requests
        avg_out = m.avg_output_tokens_per_request
        if avg_out is None and m.total_requests > 0:
            avg_out = m.total_output_tokens / m.total_requests

        if (avg_in is not None and avg_in >= 4000.0) or (avg_out is not None and avg_out >= 1500.0):
            savings = (
                _round_savings(m.monthly_cost_usd * 0.25)
                if m.monthly_cost_usd is not None
                else None
            )
            recs.append(
                RecommendationEvidenceContract(
                    rule_id="OPT-EXCESSIVE-TOKENS",
                    affected_resource=m.endpoint_or_model_id,
                    observation_period=m.observation_period,
                    evidence=(
                        f"Model '{m.model_name}' averaged {avg_in or 0.0:.0f} input tokens and "
                        f"{avg_out or 0.0:.0f} output tokens per request."
                    ),
                    cost_basis=m.cost_basis,
                    proposed_action="Trim RAG context chunks, compress system prompts, and enforce strict max_tokens output budgets.",
                    savings_formula="monthly_cost_usd * 0.25",
                    assumptions=[
                        "25% token reduction achievable via top-k context pruning and concise output schemas",
                    ],
                    confidence_pct=80 if sufficiency == "SUFFICIENT" else 58,
                    operational_risk="Low",
                    data_sufficiency=sufficiency,
                    overlap_group=f"ai_tokens:{m.endpoint_or_model_id}",
                    estimated_monthly_savings_usd=savings,
                )
            )

        # 10. Low cache utilization
        cache_rate = m.cache_hit_rate_pct
        if cache_rate is None and m.total_input_tokens > 0:
            cache_rate = (m.cached_input_tokens / m.total_input_tokens) * 100.0
        repetitive_ok = m.repetitive_prompt_ratio is None or m.repetitive_prompt_ratio >= 0.30
        if (
            m.total_requests >= 100
            and cache_rate is not None
            and cache_rate < 20.0
            and repetitive_ok
        ):
            savings = (
                _round_savings(m.monthly_cost_usd * 0.20)
                if m.monthly_cost_usd is not None
                else None
            )
            recs.append(
                RecommendationEvidenceContract(
                    rule_id="OPT-LOW-CACHE-UTILIZATION",
                    affected_resource=m.endpoint_or_model_id,
                    observation_period=m.observation_period,
                    evidence=(
                        f"Model '{m.model_name}' has {cache_rate:.1f}% prompt cache hit rate "
                        f"across {m.total_requests} requests (below 20% target)."
                    ),
                    cost_basis=m.cost_basis,
                    proposed_action="Reorder static system/few-shot prefixes for KV/prompt caching and add semantic response caching.",
                    savings_formula="monthly_cost_usd * 0.20",
                    assumptions=[
                        "Static prompt prefixes are >=30% of input tokens and eligible for cached-token discount",
                    ],
                    confidence_pct=78 if sufficiency == "SUFFICIENT" else 55,
                    operational_risk="Low",
                    data_sufficiency=sufficiency,
                    overlap_group=f"ai_cache:{m.endpoint_or_model_id}",
                    estimated_monthly_savings_usd=savings,
                )
            )

        # 11. Suitable model substitution (explicitly acknowledging quality/workload suitability)
        task_lower = m.workload_task_type.strip().lower()
        if m.model_tier.upper() == "FRONTIER" and task_lower in _SUITABLE_SUBSTITUTION_TASKS:
            sub_model = m.suggested_substitute_model or "task-tuned small/mid-tier model"
            reduction_pct = min(85.0, max(10.0, m.substitute_cost_reduction_pct))
            savings = (
                _round_savings(m.monthly_cost_usd * (reduction_pct / 100.0))
                if m.monthly_cost_usd is not None
                else None
            )
            recs.append(
                RecommendationEvidenceContract(
                    rule_id="OPT-MODEL-SUBSTITUTION",
                    affected_resource=m.endpoint_or_model_id,
                    observation_period=m.observation_period,
                    evidence=(
                        f"Frontier model '{m.model_name}' is serving '{m.workload_task_type}' workload "
                        f"which is structurally suitable for substitution with '{sub_model}'."
                    ),
                    cost_basis=m.cost_basis,
                    proposed_action=(
                        f"Evaluate substituting '{m.model_name}' with '{sub_model}' for "
                        f"'{m.workload_task_type}' tasks after passing offline golden-set quality validation."
                    ),
                    savings_formula=f"monthly_cost_usd * {reduction_pct / 100.0:.2f}",
                    assumptions=[
                        f"Workload suitability: '{m.workload_task_type}' is a bounded task suitable for smaller models",
                        "Quality gate: >=95% accuracy/equivalence on golden evaluation dataset required prior to cutover",
                        "Canary rollout with automated quality fallback before full traffic shift",
                    ],
                    confidence_pct=75 if sufficiency == "SUFFICIENT" else 52,
                    operational_risk="Medium",
                    data_sufficiency=sufficiency,
                    overlap_group=f"ai_model:{m.endpoint_or_model_id}",
                    estimated_monthly_savings_usd=savings,
                )
            )
    return recs


def evaluate_all_optimization_rules(
    payload: OptimizationEvaluationInput,
) -> list[RecommendationEvidenceContract]:
    """Run all 11 deterministic optimization rule categories over input telemetry."""
    recs: list[RecommendationEvidenceContract] = []
    recs.extend(evaluate_compute_rules(payload.compute_resources))
    recs.extend(evaluate_job_rules(payload.jobs))
    recs.extend(evaluate_warehouse_rules(payload.warehouses))
    recs.extend(evaluate_ai_model_rules(payload.ai_models))
    return recs


def aggregate_non_overlapping_savings(
    recs: Sequence[RecommendationEvidenceContract],
) -> NonOverlappingSavingsSummary:
    """Group recommendations by ``overlap_group`` and take max(savings) per group.

    Prevents double-counting when multiple rules apply to the same underlying
    resource (e.g., idle + oversized + uptime on the same cluster, or high-cost
    AI model + model substitution on the same endpoint).
    """
    grouped: dict[str, list[RecommendationEvidenceContract]] = {}
    gross = 0.0
    insufficient_count = 0

    for rec in recs:
        grouped.setdefault(rec.overlap_group, []).append(rec)
        if rec.data_sufficiency == "INSUFFICIENT" or rec.estimated_monthly_savings_usd is None:
            insufficient_count += 1
        else:
            gross += max(0.0, rec.estimated_monthly_savings_usd)

    group_breakdown: dict[str, float] = {}
    winning_rule_ids: list[str] = []
    total_non_overlapping = 0.0

    for group_name, items in sorted(grouped.items()):
        priced = [
            (max(0.0, item.estimated_monthly_savings_usd), item.rule_id)
            for item in items
            if item.estimated_monthly_savings_usd is not None
        ]
        if priced:
            best_val, best_rule = max(priced, key=lambda pair: pair[0])
            rounded_best = round(best_val, 2)
            group_breakdown[group_name] = rounded_best
            winning_rule_ids.append(best_rule)
            total_non_overlapping += rounded_best
        else:
            group_breakdown[group_name] = 0.0

    total_rounded = round(total_non_overlapping, 2)
    gross_rounded = round(gross, 2)
    deduction = round(max(0.0, gross_rounded - total_rounded), 2)

    return NonOverlappingSavingsSummary(
        total_monthly_savings_usd=total_rounded,
        gross_unadjusted_savings_usd=gross_rounded,
        overlap_deduction_usd=deduction,
        group_breakdown=group_breakdown,
        winning_rule_ids=winning_rule_ids,
        recommendation_count=len(recs),
        insufficient_data_count=insufficient_count,
    )


def _build_deterministic_summary(rec: RecommendationEvidenceContract) -> str:
    savings_str = (
        f"${rec.estimated_monthly_savings_usd:,.2f}/month"
        if rec.estimated_monthly_savings_usd is not None
        else "unquantified (insufficient cost data)"
    )
    return (
        f"[{rec.rule_id}] Resource {rec.affected_resource} ({rec.observation_period}): "
        f"{rec.evidence} Recommended action: {rec.proposed_action} "
        f"Estimated savings: {savings_str} (confidence {rec.confidence_pct}%, "
        f"risk {rec.operational_risk}, basis {rec.cost_basis.value})."
    )


def _contains_ungrounded_dollar_numbers(text: str, rec: RecommendationEvidenceContract) -> bool:
    """Return True if narrative introduces dollar amounts not present in the contract."""
    allowed_numbers: set[float] = set()
    if rec.estimated_monthly_savings_usd is not None:
        allowed_numbers.add(round(rec.estimated_monthly_savings_usd, 2))
    for source_text in (rec.evidence, rec.proposed_action, rec.savings_formula, *rec.assumptions):
        for match in _DOLLAR_PATTERN.findall(source_text):
            try:
                allowed_numbers.add(round(float(match.replace(",", "")), 2))
            except ValueError:
                continue

    for match in _DOLLAR_PATTERN.findall(text):
        try:
            val = round(float(match.replace(",", "")), 2)
        except ValueError:
            continue
        if all(abs(val - allowed) > 0.01 for allowed in allowed_numbers):
            return True
    return False


async def explain_recommendation_with_groq(
    rec: RecommendationEvidenceContract,
    *,
    settings: Settings | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> NarrativeExplanation:
    """Summarize a validated deterministic recommendation using Groq when configured.

    Strictly advisory: never invents numbers. Falls back cleanly to a deterministic
    template summary if Groq is unconfigured, disabled, errors, or produces
    ungrounded dollar figures.
    """
    deterministic_text = _build_deterministic_summary(rec)
    provider = GroqOptimizationProvider(settings=settings)
    readiness = provider.get_readiness()

    if not readiness.live_inference_ready:
        reason = "; ".join(readiness.blocking_reasons) or "Groq is not configured or enabled."
        return NarrativeExplanation(
            rule_id=rec.rule_id,
            affected_resource=rec.affected_resource,
            summary=deterministic_text,
            source="deterministic_fallback",
            model=None,
            fallback_reason=reason,
            validated_savings_usd=rec.estimated_monthly_savings_usd,
        )

    api_key = provider._get_api_key()
    base_url = provider._validate_base_url()
    model = provider.resolve_model()

    contract_payload: dict[str, Any] = json.loads(rec.model_dump_json())
    safe_payload = redact_secrets(json.dumps(contract_payload, sort_keys=True))

    messages = [
        {
            "role": "system",
            "content": (
                "You are a FinOps analyst. Summarize ONLY the validated deterministic "
                "recommendation JSON provided. Do NOT invent, extrapolate, or alter any "
                "numbers, prices, savings, or percentages."
            ),
        },
        {
            "role": "user",
            "content": f"Summarize this validated recommendation concisely in 2-3 sentences:\n{safe_payload}",
        },
    ]

    try:
        if http_client is not None:
            resp = await http_client.post(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": messages,
                    "temperature": 0.1,
                    "max_tokens": 250,
                },
                timeout=15.0,
            )
        else:
            async with httpx.AsyncClient(verify=_build_tls_context(), timeout=15.0) as client:
                resp = await client.post(
                    f"{base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": model,
                        "messages": messages,
                        "temperature": 0.1,
                        "max_tokens": 250,
                    },
                )
        resp.raise_for_status()
        data = resp.json()
        content = str(data["choices"][0]["message"]["content"]).strip()
        if not content or _contains_ungrounded_dollar_numbers(content, rec):
            return NarrativeExplanation(
                rule_id=rec.rule_id,
                affected_resource=rec.affected_resource,
                summary=deterministic_text,
                source="deterministic_fallback",
                model=model,
                fallback_reason="Groq output was empty or contained ungrounded dollar figures.",
                validated_savings_usd=rec.estimated_monthly_savings_usd,
            )
        return NarrativeExplanation(
            rule_id=rec.rule_id,
            affected_resource=rec.affected_resource,
            summary=redact_secrets(content),
            source="groq",
            model=model,
            fallback_reason=None,
            validated_savings_usd=rec.estimated_monthly_savings_usd,
        )
    except Exception as exc:
        logger.warning("groq_explain_fallback", rule_id=rec.rule_id, error=str(exc))
        return NarrativeExplanation(
            rule_id=rec.rule_id,
            affected_resource=rec.affected_resource,
            summary=deterministic_text,
            source="deterministic_fallback",
            model=model,
            fallback_reason=f"Groq request failed: {exc}",
            validated_savings_usd=rec.estimated_monthly_savings_usd,
        )
