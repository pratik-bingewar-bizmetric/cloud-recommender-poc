"""Phase D6 Databricks Job Complexity Scoring, Deterministic Optimization & Groq AI Enrichment."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cloud_recommender.core.config import Settings, get_settings
from cloud_recommender.db.models import (
    DatabricksAiInvocationRecordModel,
    DatabricksComplexityAssessmentModel,
    DatabricksOptimizationRecommendationModel,
    DatabricksOptimizationRunModel,
)
from cloud_recommender.schemas.databricks_compute_cost import (
    ComputePerformanceResponse,
    CostAnalysisResponse,
    TelemetryCoverageStatus,
)
from cloud_recommender.schemas.databricks_jobs import (
    ComputeType,
    HistoryCoverageStatus,
    JobIntelligenceResponse,
    JobInventoryItem,
    SpotPolicy,
)
from cloud_recommender.schemas.databricks_optimization import (
    AiInvocationRecord,
    AnalysisMode,
    CodeComparison,
    ComplexityDimensionScore,
    ComplexityLevel,
    EnrichOptimizationRequest,
    EvidenceReference,
    FinancialBenefitsSummary,
    JobComplexityAssessment,
    OptimizationAnalysisResponse,
    OptimizationRecommendation,
    OptimizationRoadmapResponse,
    OptimizationSummaryMetrics,
    RoadmapItem,
    RoadmapPhase,
    RoadmapPhaseId,
)
from cloud_recommender.schemas.databricks_source import (
    SourceAccessStatus,
    SourceIntelligenceResponse,
    SourceRecord,
)
from cloud_recommender.services.databricks.groq_provider import (
    PROMPT_VERSION,
    GroqOptimizationProvider,
    GroqProviderError,
    redact_secrets,
)

logger = structlog.get_logger(__name__)

RULE_VERSION = "d6-rules-v1"
SCORING_VERSION = "d6-complexity-v1"


def compute_evidence_version(
    jobs_resp: JobIntelligenceResponse,
    source_resp: SourceIntelligenceResponse,
    compute_resp: ComputePerformanceResponse,
    cost_resp: CostAnalysisResponse,
) -> tuple[str, str]:
    """Compute deterministic evidence version and combined source hash from persisted D3-D5 state."""
    job_part = ",".join(
        f"{j.job_id}:{j.task_count}:{j.dag_depth}:{j.performance_metrics.sample_runs_count}"
        for j in sorted(jobs_resp.jobs, key=lambda item: item.job_id)
    )
    eligible_sources = [r for r in source_resp.records if not r.is_standalone_validation_sample]
    source_hash_raw = "|".join(
        f"{r.job_id}:{r.task_key}:{r.sha256_content_hash or r.accessibility_status.value}"
        for r in sorted(eligible_sources, key=lambda item: (item.job_id, item.task_key))
    )
    source_hash = hashlib.sha256(source_hash_raw.encode("utf-8")).hexdigest()[:16]
    compute_part = (
        f"{compute_resp.total_compute_snapshots}:{compute_resp.telemetry_coverage.value}:"
        f"{cost_resp.billing_coverage.value}:{cost_resp.pricing_coverage.value}"
    )
    combined = f"{job_part}|{source_hash}|{compute_part}"
    evidence_version = hashlib.sha256(combined.encode("utf-8")).hexdigest()[:16]
    return evidence_version, source_hash


def build_cache_key(
    *,
    tenant_id: str,
    connection_id: str,
    workspace_id: str,
    source_hash: str,
    evidence_version: str,
    rule_version: str,
    prompt_version: str | None,
    model: str | None,
    analysis_mode: AnalysisMode,
) -> str:
    """Build deterministic cache key for recommendations and AI enrichment."""
    raw = "|".join(
        [
            tenant_id,
            connection_id,
            workspace_id,
            source_hash,
            evidence_version,
            rule_version,
            prompt_version or "none",
            model or "deterministic",
            analysis_mode,
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def assess_job_complexity(
    job: JobInventoryItem,
    job_sources: list[SourceRecord],
    cost_resp: CostAnalysisResponse,
    now: datetime,
) -> JobComplexityAssessment:
    """Compute versioned job complexity score without treating unavailable metrics as zero."""
    dimensions: list[ComplexityDimensionScore] = []
    missing_signals: list[str] = []

    # 1. Task count (max 20)
    task_score = min(20, job.task_count * 4)
    dimensions.append(
        ComplexityDimensionScore(
            dimension="task_count",
            score=task_score,
            max_score=20,
            available=True,
            basis=f"{job.task_count} task(s) defined in job DAG.",
        )
    )

    # 2. DAG depth & branching (max 15)
    dag_score = min(15, max(3, job.dag_depth * 5))
    dimensions.append(
        ComplexityDimensionScore(
            dimension="dag_depth",
            score=dag_score,
            max_score=15,
            available=True,
            basis=f"Observed DAG depth of {job.dag_depth}.",
        )
    )

    # 3. Execution history & volatility (max 15)
    if (
        job.history_status == HistoryCoverageStatus.HISTORY_UNAVAILABLE
        or job.performance_metrics.sample_runs_count == 0
    ):
        dimensions.append(
            ComplexityDimensionScore(
                dimension="execution_history",
                score=None,
                max_score=15,
                available=False,
                basis="No observed runs in the retention/observation window.",
            )
        )
        missing_signals.append("execution_history")
    else:
        hist_score = 5
        if job.performance_metrics.sample_runs_count >= 5:
            hist_score += 3
        if job.performance_metrics.success_rate_percent < 90.0:
            hist_score += 4
        if job.performance_metrics.p90_duration_seconds >= 1800:
            hist_score += 3
        dimensions.append(
            ComplexityDimensionScore(
                dimension="execution_history",
                score=min(15, hist_score),
                max_score=15,
                available=True,
                basis=(
                    f"{job.performance_metrics.sample_runs_count} run(s) observed, "
                    f"{job.performance_metrics.success_rate_percent:.1f}% success rate."
                ),
            )
        )

    # 4. Source code complexity (max 15)
    accessible_sources = [
        s for s in job_sources if s.accessibility_status == SourceAccessStatus.SOURCE_ACCESSIBLE
    ]
    if not accessible_sources:
        dimensions.append(
            ComplexityDimensionScore(
                dimension="source_complexity",
                score=None,
                max_score=15,
                available=False,
                basis="No accessible job-associated source code analyzed.",
            )
        )
        missing_signals.append("source_complexity")
    else:
        total_loc = sum(s.complexity_metrics.source_lines for s in accessible_sources)
        total_findings = sum(s.finding_count for s in accessible_sources)
        src_score = min(15, 4 + (total_loc // 60) + (total_findings * 2))
        dimensions.append(
            ComplexityDimensionScore(
                dimension="source_complexity",
                score=src_score,
                max_score=15,
                available=True,
                basis=f"{len(accessible_sources)} accessible source(s), {total_loc} LOC, {total_findings} finding(s).",
            )
        )

    # 5. Dependencies (max 10)
    has_wheel = any(t.task_type == "python_wheel_task" for t in job.tasks)
    dep_count = sum(len(s.dependencies.python_imports) for s in accessible_sources)
    if accessible_sources or has_wheel:
        dep_score = min(10, (5 if has_wheel else 0) + min(5, dep_count))
        dimensions.append(
            ComplexityDimensionScore(
                dimension="dependencies",
                score=dep_score,
                max_score=10,
                available=True,
                basis="Derived from task library/wheel definitions and parsed imports.",
            )
        )
    else:
        dimensions.append(
            ComplexityDimensionScore(
                dimension="dependencies",
                score=None,
                max_score=10,
                available=False,
                basis="Package/library dependency telemetry unavailable without source access.",
            )
        )
        missing_signals.append("dependencies")

    # 6. Compute requirements (max 10)
    compute_types = job.evidence.compute_types_observed
    if compute_types:
        comp_score = 4 if ComputeType.SERVERLESS in compute_types else 7
        if job.evidence.has_all_purpose_cluster or len(compute_types) > 1:
            comp_score = 9
        dimensions.append(
            ComplexityDimensionScore(
                dimension="compute_requirements",
                score=comp_score,
                max_score=10,
                available=True,
                basis=f"Compute types observed: {', '.join(c.value for c in compute_types)}.",
            )
        )
    else:
        dimensions.append(
            ComplexityDimensionScore(
                dimension="compute_requirements",
                score=None,
                max_score=10,
                available=False,
                basis="No compute type metadata attached to tasks.",
            )
        )
        missing_signals.append("compute_requirements")

    # 7. Schedule & concurrency (max 10)
    sched_score = 3
    if job.schedule_quartz_expression:
        sched_score += 4
    if job.max_concurrent_runs > 1:
        sched_score += 3
    dimensions.append(
        ComplexityDimensionScore(
            dimension="schedule_and_concurrency",
            score=min(10, sched_score),
            max_score=10,
            available=True,
            basis=(
                f"Schedule={'configured' if job.schedule_quartz_expression else 'manual/unscheduled'}, "
                f"max_concurrent_runs={job.max_concurrent_runs}."
            ),
        )
    )

    # 8. Data volume / billing cost signal (max 5)
    if cost_resp.billing_coverage == TelemetryCoverageStatus.AVAILABLE:
        dimensions.append(
            ComplexityDimensionScore(
                dimension="billing_and_data_volume",
                score=3,
                max_score=5,
                available=True,
                basis="Billing telemetry available for workload sizing.",
            )
        )
    else:
        dimensions.append(
            ComplexityDimensionScore(
                dimension="billing_and_data_volume",
                score=None,
                max_score=5,
                available=False,
                basis="System billing/data volume telemetry unavailable (requires SQL approval).",
            )
        )
        missing_signals.append("billing_and_data_volume")

    available_dims = [d for d in dimensions if d.available and d.score is not None]
    available_max = sum(d.max_score for d in available_dims)
    raw_score = sum(int(d.score) for d in available_dims if d.score is not None)
    completeness = round(available_max / 100.0, 2)

    if completeness < 0.35 or available_max == 0:
        level: ComplexityLevel = "Insufficient evidence"
        normalized_score: int | None = None
    else:
        normalized_score = round((raw_score / available_max) * 100)
        if normalized_score < 35:
            level = "Small"
        elif normalized_score < 70:
            level = "Medium"
        else:
            level = "Large"

    is_preliminary = len(missing_signals) > 0
    preliminary_reason = (
        f"Structural-only/partial assessment; missing signals: {', '.join(missing_signals)}."
        if is_preliminary
        else None
    )

    return JobComplexityAssessment(
        job_id=job.job_id,
        job_name=job.job_name,
        complexity_level=level,
        total_score=normalized_score,
        max_possible_score=100,
        scoring_version=SCORING_VERSION,
        is_preliminary=is_preliminary,
        preliminary_reason=preliminary_reason,
        evidence_completeness=completeness,
        dimensions=dimensions,
        missing_signals=missing_signals,
        assessed_at=now,
    )


def _make_rec_id(rule_id: str, scope_id: str) -> str:
    digest = hashlib.sha256(f"{rule_id}:{scope_id}".encode()).hexdigest()[:10]
    return f"{rule_id}-{digest}"


def generate_deterministic_recommendations(
    *,
    tenant_id: str,
    connection_id: str,
    workspace_id: str,
    jobs_resp: JobIntelligenceResponse,
    source_resp: SourceIntelligenceResponse,
    compute_resp: ComputePerformanceResponse,
    cost_resp: CostAnalysisResponse,
    assessments_by_job: dict[str, JobComplexityAssessment],
    evidence_version: str,
    source_hash: str,
    now: datetime,
) -> tuple[list[OptimizationRecommendation], int]:
    """Generate deterministic, evidence-backed recommendations without any LLM."""
    recommendations: dict[str, OptimizationRecommendation] = {}
    cache_key = build_cache_key(
        tenant_id=tenant_id,
        connection_id=connection_id,
        workspace_id=workspace_id,
        source_hash=source_hash,
        evidence_version=evidence_version,
        rule_version=RULE_VERSION,
        prompt_version=None,
        model=None,
        analysis_mode="deterministic_only",
    )

    # Strictly exclude standalone validation samples from job recommendations
    standalone_count = sum(1 for r in source_resp.records if r.is_standalone_validation_sample)
    if source_resp.standalone_validation_sample is not None and standalone_count == 0:
        standalone_count = 1
    eligible_sources = [r for r in source_resp.records if not r.is_standalone_validation_sample]
    sources_by_job: dict[str, list[SourceRecord]] = {}
    for src in eligible_sources:
        sources_by_job.setdefault(src.job_id, []).append(src)

    billing_available = cost_resp.billing_coverage == TelemetryCoverageStatus.AVAILABLE
    savings_basis_unavailable = (
        "Savings USD is null because billing (system.billing.usage) and catalog list_prices "
        "telemetry are unavailable pending SQL approval."
    )

    for job in jobs_resp.jobs:
        assessment = assessments_by_job.get(job.job_id)
        complexity = assessment.complexity_level if assessment else "Insufficient evidence"
        job_sources = sources_by_job.get(job.job_id, [])
        compute_types = set(job.evidence.compute_types_observed)
        spot_policies = set(job.evidence.spot_policies_observed)
        is_serverless_only = compute_types == {ComputeType.SERVERLESS}

        # Rule 1: All-purpose interactive cluster on scheduled/automated job
        if job.evidence.has_all_purpose_cluster:
            rec_id = _make_rec_id("DBX-OPT-001", job.job_id)
            recommendations[rec_id] = OptimizationRecommendation(
                recommendation_id=rec_id,
                rule_id="DBX-OPT-001",
                title=f"Migrate job '{job.job_name}' off All-Purpose interactive compute",
                category="cost_optimization",
                priority="High",
                confidence_score=0.92,
                source_type="deterministic",
                job_id=job.job_id,
                job_name=job.job_name,
                complexity_level=complexity,
                evidence_summary=(
                    f"Job '{job.job_name}' references an All-Purpose interactive cluster rather than "
                    "ephemeral Automated Job Compute or Serverless."
                ),
                evidence_references=[
                    EvidenceReference(
                        source_layer="D3",
                        entity_type="job",
                        entity_id=job.job_id,
                        summary=f"has_all_purpose_cluster=True across {job.task_count} task(s).",
                        observed_at=jobs_resp.retrieved_at,
                    )
                ],
                affected_tasks=[t.task_key for t in job.tasks],
                affected_clusters=[
                    t.existing_cluster_id  # type: ignore[attr-defined]
                    for t in job.tasks
                    if t.existing_cluster_id  # type: ignore[attr-defined]
                ],
                affected_paths=[],
                problem_statement=(
                    "All-Purpose compute incurs higher DBU rates than Automated Jobs Compute and "
                    "frequently remains idle between scheduled executions."
                ),
                proposed_change=(
                    "Replace existing_cluster_id references with an ephemeral job_cluster definition "
                    "or Serverless job compute."
                ),
                implementation_steps=[
                    "Audit whether any task requires shared interactive cluster state or init scripts.",
                    "Define a job_cluster spec (or switch to Serverless) in the Databricks Job definition.",
                    "Validate one non-production run before updating the production schedule.",
                ],
                code_comparison=None,
                estimated_monthly_savings_usd=None,
                savings_basis=savings_basis_unavailable
                if not billing_available
                else "Based on DBU rate differential.",
                estimated_runtime_change=None,
                assumptions=[
                    "Tasks do not depend on persistent local driver state across separate job runs."
                ],
                risks_and_tradeoffs=[
                    "Classic job clusters add cluster startup latency (~2-5 min) compared to warm all-purpose clusters."
                ],
                implementation_effort="Low",
                requires_human_approval=True,
                validation_steps=[
                    "Run job once in staging with job_cluster and confirm identical output row counts."
                ],
                rollback_plan="Restore existing_cluster_id in the job JSON definition.",
                analysis_mode="deterministic_only",
                provider=None,
                model=None,
                prompt_version=None,
                rule_version=RULE_VERSION,
                evidence_version=evidence_version,
                cache_key=cache_key,
                cache_hit=False,
                generated_at=now,
            )

        # Rule 2: Fixed-size classic compute (never for SERVERLESS)
        if job.evidence.has_fixed_size_cluster and not is_serverless_only:
            rec_id = _make_rec_id("DBX-OPT-002", job.job_id)
            recommendations[rec_id] = OptimizationRecommendation(
                recommendation_id=rec_id,
                rule_id="DBX-OPT-002",
                title=f"Enable autoscaling on fixed-size classic cluster for '{job.job_name}'",
                category="compute_rightsizing",
                priority="Medium",
                confidence_score=0.85,
                source_type="deterministic",
                job_id=job.job_id,
                job_name=job.job_name,
                complexity_level=complexity,
                evidence_summary=(
                    f"Job '{job.job_name}' uses a fixed-size classic cluster configuration without autoscaling."
                ),
                evidence_references=[
                    EvidenceReference(
                        source_layer="D3",
                        entity_type="job",
                        entity_id=job.job_id,
                        summary="has_fixed_size_cluster=True detected in task cluster config.",
                        observed_at=jobs_resp.retrieved_at,
                    )
                ],
                affected_tasks=[t.task_key for t in job.tasks],
                affected_clusters=[],
                affected_paths=[],
                problem_statement=(
                    "Fixed-size clusters provision peak worker count for the entire run, including "
                    "driver-only setup, metadata, and tail stages."
                ),
                proposed_change=(
                    "Configure bounded Enhanced Autoscaling (min_workers=1 or 2, max_workers=current fixed count) "
                    "or evaluate Serverless."
                ),
                implementation_steps=[
                    "Inspect Spark UI / node_timeline once compute telemetry is approved.",
                    "Set autoscale.min_workers and autoscale.max_workers in new_cluster.",
                ],
                code_comparison=None,
                estimated_monthly_savings_usd=None,
                savings_basis=savings_basis_unavailable
                if not billing_available
                else "Based on observed idle worker DBU hours.",
                estimated_runtime_change=None,
                assumptions=["Workload parallelism varies across stages."],
                risks_and_tradeoffs=[
                    "Rapid scale-down during shuffle-heavy stages can trigger recomputation if aggressive."
                ],
                implementation_effort="Low",
                requires_human_approval=True,
                validation_steps=["Compare wall-clock duration and executor count across 3 runs."],
                rollback_plan="Revert autoscale block back to num_workers.",
                analysis_mode="deterministic_only",
                provider=None,
                model=None,
                prompt_version=None,
                rule_version=RULE_VERSION,
                evidence_version=evidence_version,
                cache_key=cache_key,
                cache_hit=False,
                generated_at=now,
            )

        # Rule 3: Spot eligibility (NEVER recommend if SPOT_WITH_FALLBACK already configured or SERVERLESS)
        if (
            job.evidence.is_spot_eligible
            and not is_serverless_only
            and SpotPolicy.SPOT_WITH_FALLBACK not in spot_policies
        ):
            rec_id = _make_rec_id("DBX-OPT-003", job.job_id)
            recommendations[rec_id] = OptimizationRecommendation(
                recommendation_id=rec_id,
                rule_id="DBX-OPT-003",
                title=f"Evaluate SPOT_WITH_FALLBACK worker policy for '{job.job_name}'",
                category="cost_optimization",
                priority="Medium",
                confidence_score=0.80,
                source_type="deterministic",
                job_id=job.job_id,
                job_name=job.job_name,
                complexity_level=complexity,
                evidence_summary=(
                    f"Job '{job.job_name}' runs on classic non-serverless compute without SPOT_WITH_FALLBACK."
                ),
                evidence_references=[
                    EvidenceReference(
                        source_layer="D3",
                        entity_type="job",
                        entity_id=job.job_id,
                        summary=f"spot_policies_observed={[p.value for p in spot_policies]}.",
                        observed_at=jobs_resp.retrieved_at,
                    )
                ],
                affected_tasks=[t.task_key for t in job.tasks],
                affected_clusters=[],
                affected_paths=[],
                problem_statement="All-on-demand worker nodes incur higher cloud EC2/VM infrastructure cost.",
                proposed_change="Use SPOT_WITH_FALLBACK for worker nodes while keeping the driver node on-demand.",
                implementation_steps=[
                    "Confirm job is idempotent and not bound by strict sub-minute SLA.",
                    "Set aws_attributes.availability = SPOT_WITH_FALLBACK (with on-demand driver).",
                ],
                code_comparison=None,
                estimated_monthly_savings_usd=None,
                savings_basis="Cloud infra VM savings cannot be computed until AWS/Azure billing telemetry is linked.",
                estimated_runtime_change=None,
                assumptions=["Workload tolerates occasional worker preemption."],
                risks_and_tradeoffs=[
                    "Spot interruption during long shuffles can extend runtime slightly."
                ],
                implementation_effort="Low",
                requires_human_approval=True,
                validation_steps=["Verify run completion reliability over 5 scheduled runs."],
                rollback_plan="Set availability back to ON_DEMAND.",
                analysis_mode="deterministic_only",
                provider=None,
                model=None,
                prompt_version=None,
                rule_version=RULE_VERSION,
                evidence_version=evidence_version,
                cache_key=cache_key,
                cache_hit=False,
                generated_at=now,
            )

        # Rule 4: Retry / timeout hygiene
        if job.evidence.retry_policy_risk or job.timeout_seconds is None:
            rec_id = _make_rec_id("DBX-OPT-004", job.job_id)
            recommendations[rec_id] = OptimizationRecommendation(
                recommendation_id=rec_id,
                rule_id="DBX-OPT-004",
                title=f"Configure bounded timeout and retry guardrails for '{job.job_name}'",
                category="reliability",
                priority="Medium" if job.schedule_quartz_expression else "Low",
                confidence_score=0.90,
                source_type="deterministic",
                job_id=job.job_id,
                job_name=job.job_name,
                complexity_level=complexity,
                evidence_summary=(
                    f"Job '{job.job_name}' has timeout_seconds={job.timeout_seconds} and "
                    f"retry_policy_risk={job.evidence.retry_policy_risk}."
                ),
                evidence_references=[
                    EvidenceReference(
                        source_layer="D3",
                        entity_type="job",
                        entity_id=job.job_id,
                        summary=f"timeout_seconds={job.timeout_seconds}, max_concurrent_runs={job.max_concurrent_runs}.",
                        observed_at=jobs_resp.retrieved_at,
                    )
                ],
                affected_tasks=[t.task_key for t in job.tasks],
                affected_clusters=[],
                affected_paths=[],
                problem_statement=(
                    "Jobs without explicit timeouts or bounded retries risk runaway compute spend "
                    "on hung tasks or transient upstream API glitches."
                ),
                proposed_change="Set explicit job/task timeout_seconds and bounded max_retries (e.g., 1-2 with backoff).",
                implementation_steps=[
                    "Baseline p90 run duration once sufficient run history is available.",
                    "Set timeout_seconds to 2x-3x expected p90 runtime and configure task max_retries.",
                ],
                code_comparison=None,
                estimated_monthly_savings_usd=None,
                savings_basis="Preventive guardrail against runaway DBU spend; no historical overrun cost measured.",
                estimated_runtime_change=None,
                assumptions=["Tasks are idempotent on retry (e.g., MERGE/Delta overwrites)."],
                risks_and_tradeoffs=[
                    "Too-tight timeouts can prematurely terminate legitimate peak-volume runs."
                ],
                implementation_effort="Low",
                requires_human_approval=True,
                validation_steps=["Confirm timeout exceeds maximum historical run duration."],
                rollback_plan="Adjust or clear timeout_seconds in job settings.",
                analysis_mode="deterministic_only",
                provider=None,
                model=None,
                prompt_version=None,
                rule_version=RULE_VERSION,
                evidence_version=evidence_version,
                cache_key=cache_key,
                cache_hit=False,
                generated_at=now,
            )

        # Rule 5: Failure frequency / long-running outlier
        if job.evidence.failure_frequency_risk or job.evidence.long_running_outlier:
            rec_id = _make_rec_id("DBX-OPT-005", job.job_id)
            recommendations[rec_id] = OptimizationRecommendation(
                recommendation_id=rec_id,
                rule_id="DBX-OPT-005",
                title=f"Investigate execution failures or runtime outliers in '{job.job_name}'",
                category="reliability",
                priority="High",
                confidence_score=0.88,
                source_type="deterministic",
                job_id=job.job_id,
                job_name=job.job_name,
                complexity_level=complexity,
                evidence_summary=(
                    f"Observed {job.performance_metrics.sample_runs_count} run(s) with "
                    f"{job.performance_metrics.success_rate_percent:.1f}% success rate and "
                    f"p90 duration {job.performance_metrics.p90_duration_seconds:.0f}s."
                ),
                evidence_references=[
                    EvidenceReference(
                        source_layer="D3",
                        entity_type="job_runs",
                        entity_id=job.job_id,
                        summary=f"last_run_status={job.performance_metrics.last_run_status}.",
                        observed_at=job.performance_metrics.last_run_at,
                    )
                ],
                affected_tasks=[t.task_key for t in job.tasks],
                affected_clusters=[],
                affected_paths=[],
                problem_statement="Repeated failures or high duration variance waste compute DBUs and delay downstream SLAs.",
                proposed_change="Inspect failed task run error traces, skew metrics, and upstream data readiness.",
                implementation_steps=[
                    "Review failed run output and Spark driver logs.",
                    "Add pre-flight data availability checks and AQE skew-join tuning where applicable.",
                ],
                code_comparison=None,
                estimated_monthly_savings_usd=None,
                savings_basis=savings_basis_unavailable
                if not billing_available
                else "Wasted DBU cost of failed runs.",
                estimated_runtime_change=None,
                assumptions=["Failures are remediable via task/code or retry adjustments."],
                risks_and_tradeoffs=["Requires developer investigation of task run logs."],
                implementation_effort="Medium",
                requires_human_approval=True,
                validation_steps=["Verify >95% success rate over next 5 runs."],
                rollback_plan="No infrastructure change required until root cause is fixed.",
                analysis_mode="deterministic_only",
                provider=None,
                model=None,
                prompt_version=None,
                rule_version=RULE_VERSION,
                evidence_version=evidence_version,
                cache_key=cache_key,
                cache_hit=False,
                generated_at=now,
            )

        # Rule 6: Job-associated D4 Source Code Findings
        findings = [
            (src, f)
            for src in job_sources
            if src.accessibility_status == SourceAccessStatus.SOURCE_ACCESSIBLE
            for f in src.findings
        ]
        if findings:
            src0, f0 = findings[0]
            rec_id = _make_rec_id("DBX-OPT-006", job.job_id)
            recommendations[rec_id] = OptimizationRecommendation(
                recommendation_id=rec_id,
                rule_id="DBX-OPT-006",
                title=f"Remediate {len(findings)} source anti-pattern(s) in '{job.job_name}'",
                category="code_quality",
                priority="High"
                if any(f.severity.value in ("high", "critical") for _, f in findings)
                else "Medium",
                confidence_score=0.89,
                source_type="deterministic",
                job_id=job.job_id,
                job_name=job.job_name,
                complexity_level=complexity,
                evidence_summary=(
                    f"Job-associated accessible source '{src0.normalized_path or src0.original_path}' "
                    f"contains {len(findings)} static finding(s), including '{f0.observed_pattern}'."
                ),
                evidence_references=[
                    EvidenceReference(
                        source_layer="D4",
                        entity_type="source_finding",
                        entity_id=f"{src.task_key}:{f.finding_id}",
                        summary=f"{f.observed_pattern}: {f.sanitized_evidence[:140]}",
                        observed_at=f.retrieval_timestamp,
                    )
                    for src, f in findings[:5]
                ],
                affected_tasks=sorted({src.task_key for src, _ in findings}),
                affected_clusters=[],
                affected_paths=sorted(
                    {
                        src.normalized_path or src.original_path or ""
                        for src, _ in findings
                        if (src.normalized_path or src.original_path)
                    }
                ),
                problem_statement=f0.potential_impact,
                proposed_change=f0.proposed_improvement,
                implementation_steps=[
                    "Review highlighted code lines in the authorized job-associated notebook.",
                    "Apply targeted refactor (e.g., column pruning, bounded limits, externalized config).",
                    "Run unit/integration tests and compare output schema.",
                ],
                code_comparison=CodeComparison(
                    file_path=src0.normalized_path or src0.original_path or src0.task_key,
                    before_snippet=redact_secrets(f0.sanitized_evidence),
                    after_snippet=f"# Recommended refactor for {f0.observed_pattern}\n# {f0.proposed_improvement}",
                    language=(src0.source_language or "python").lower(),
                    is_redacted=True,
                    source_hash=src0.sha256_content_hash,
                ),
                estimated_monthly_savings_usd=None,
                savings_basis="Code-level efficiency impact cannot be monetized without historical DBU attribution.",
                estimated_runtime_change=None,
                assumptions=[
                    "Refactored logic preserves downstream Delta table schema and semantics."
                ],
                risks_and_tradeoffs=["Code changes require PR review and regression validation."],
                implementation_effort="Medium",
                requires_human_approval=True,
                validation_steps=[f0.validation_approach],
                rollback_plan="Revert notebook/repo commit to prior SHA.",
                analysis_mode="deterministic_only",
                provider=None,
                model=None,
                prompt_version=None,
                rule_version=RULE_VERSION,
                evidence_version=evidence_version,
                cache_key=cache_key,
                cache_hit=False,
                generated_at=now,
            )

        # Rule 7: Unresolved / inaccessible source references for this job
        unresolved_sources = [
            s for s in job_sources if s.accessibility_status != SourceAccessStatus.SOURCE_ACCESSIBLE
        ]
        if unresolved_sources:
            rec_id = _make_rec_id("DBX-OPT-007", job.job_id)
            recommendations[rec_id] = OptimizationRecommendation(
                recommendation_id=rec_id,
                rule_id="DBX-OPT-007",
                title=f"Resolve {len(unresolved_sources)} inaccessible/external task source(s) for '{job.job_name}'",
                category="governance",
                priority="Low",
                confidence_score=0.95,
                source_type="deterministic",
                job_id=job.job_id,
                job_name=job.job_name,
                complexity_level=complexity,
                evidence_summary=(
                    f"{len(unresolved_sources)} task source(s) in '{job.job_name}' could not be analyzed "
                    f"({', '.join(sorted({s.accessibility_status.value for s in unresolved_sources}))})."
                ),
                evidence_references=[
                    EvidenceReference(
                        source_layer="D4",
                        entity_type="source_record",
                        entity_id=f"{s.job_id}:{s.task_key}",
                        summary=f"{s.source_type} -> {s.accessibility_status.value}",
                        observed_at=s.retrieval_timestamp,
                    )
                    for s in unresolved_sources[:5]
                ],
                affected_tasks=[s.task_key for s in unresolved_sources],
                affected_clusters=[],
                affected_paths=[s.original_path for s in unresolved_sources if s.original_path],
                problem_statement="Source-level Spark/SQL optimizations cannot be verified while task code is inaccessible or packaged as external wheels.",
                proposed_change="Verify object existence or grant read-only CAN READ / Git repository access for the FinOps principal.",
                implementation_steps=[
                    "Confirm whether user-scoped paths were moved or renamed.",
                    "Grant read-only workspace/Git access if code-level recommendations are desired.",
                ],
                code_comparison=None,
                estimated_monthly_savings_usd=None,
                savings_basis="Observability/coverage improvement; no direct billing impact.",
                estimated_runtime_change=None,
                assumptions=["Workspace owner approves read-only code inspection."],
                risks_and_tradeoffs=["None; read-only visibility."],
                implementation_effort="Low",
                requires_human_approval=True,
                validation_steps=[
                    "Re-run Source Intelligence refresh and confirm ACCESSIBLE status."
                ],
                rollback_plan="Revoke CAN READ permission if no longer needed.",
                analysis_mode="deterministic_only",
                provider=None,
                model=None,
                prompt_version=None,
                rule_version=RULE_VERSION,
                evidence_version=evidence_version,
                cache_key=cache_key,
                cache_hit=False,
                generated_at=now,
            )

    # Rule 9: Workspace-level Billing & Compute System Table Governance
    if cost_resp.billing_coverage != TelemetryCoverageStatus.AVAILABLE:
        rec_id = _make_rec_id("DBX-OPT-009", workspace_id)
        recommendations[rec_id] = OptimizationRecommendation(
            recommendation_id=rec_id,
            rule_id="DBX-OPT-009",
            title="Enable least-privilege billing & compute system table access for dollar-level FinOps",
            category="observability",
            priority="High",
            confidence_score=0.98,
            source_type="deterministic",
            job_id=None,
            job_name=None,
            complexity_level=None,
            evidence_summary=(
                f"Billing coverage is '{cost_resp.billing_coverage.value}' and compute telemetry is "
                f"'{compute_resp.telemetry_coverage.value}'. Unity Catalog returned missing USE SCHEMA on system.billing/compute/lakeflow."
            ),
            evidence_references=[
                EvidenceReference(
                    source_layer="D5",
                    entity_type="cost_analysis",
                    entity_id=workspace_id,
                    summary=f"billing_coverage={cost_resp.billing_coverage.value}, warehouse_state={cost_resp.warehouse_state}",
                    observed_at=cost_resp.retrieved_at,
                )
            ],
            affected_tasks=[],
            affected_clusters=[],
            affected_paths=[],
            problem_statement=(
                "Without read-only access to system.billing.usage, system.billing.list_prices, and "
                "system.compute.node_timeline, dollar savings and CPU/memory utilization cannot be quantified."
            ),
            proposed_change=(
                "Request IT administrator approval to grant USE SCHEMA + SELECT on system.billing.*, "
                "system.compute.*, and system.lakeflow.*, plus CAN USE on the designated SQL Warehouse."
            ),
            implementation_steps=[
                "Review docs/DATABRICKS_SYSTEM_TABLE_ACCESS_AND_PERMISSION_MATRIX.md.",
                "Approve bounded read-only queries in docs/DATABRICKS_BILLING_QUERY_APPROVAL_PLAN.md.",
                "Re-run D5 Cost & Compute refresh once grants are active.",
            ],
            code_comparison=None,
            estimated_monthly_savings_usd=None,
            savings_basis=savings_basis_unavailable,
            estimated_runtime_change=None,
            assumptions=["IT security approves least-privilege system table read access."],
            risks_and_tradeoffs=[
                "Starting a Serverless SQL Warehouse incurs minimum auto-stop DBU billing during query execution."
            ],
            implementation_effort="Low",
            requires_human_approval=True,
            validation_steps=[
                "Verify system_tables_access shows GRANTED via Unity Catalog tables.get."
            ],
            rollback_plan="Revoke USE SCHEMA / SELECT grants on system schemas.",
            analysis_mode="deterministic_only",
            provider=None,
            model=None,
            prompt_version=None,
            rule_version=RULE_VERSION,
            evidence_version=evidence_version,
            cache_key=cache_key,
            cache_hit=False,
            generated_at=now,
        )

    # Rule 10: SQL Warehouse & Serverless vs Classic Compute Evaluation
    warehouse_items = getattr(compute_resp, "warehouses", None) or [
        s
        for s in getattr(compute_resp, "snapshots", [])
        if "warehouse" in str(getattr(s, "compute_type", "")).lower()
    ]
    for wh in warehouse_items:
        wh_id = (
            getattr(wh, "warehouse_id", None)
            or getattr(wh, "cluster_id", None)
            or getattr(wh, "compute_id", None)
            or getattr(wh, "id", "warehouse")
        )
        auto_stop = getattr(wh, "auto_termination_minutes", None)
        if auto_stop is None:
            auto_stop = getattr(wh, "auto_stop_minutes", None)
        if auto_stop is None:
            auto_stop = getattr(wh, "auto_stop_mins", None)
        is_serverless = getattr(wh, "enable_serverless", None)
        if is_serverless is None:
            is_serverless = getattr(wh, "enable_serverless_compute", None)
        wh_name = getattr(wh, "compute_name", None) or getattr(wh, "name", wh_id)
        if (auto_stop is not None and auto_stop > 10) or is_serverless is False:
            rec_id = _make_rec_id("DBX-OPT-010", str(wh_id))
            recommendations[rec_id] = OptimizationRecommendation(
                recommendation_id=rec_id,
                rule_id="DBX-OPT-010",
                title=f"Optimize SQL Warehouse '{wh_name}' auto-stop & serverless sizing",
                category="cost_optimization",
                priority="Medium",
                confidence_score=0.85,
                source_type="deterministic",
                job_id=None,
                job_name=None,
                complexity_level=None,
                evidence_summary=(
                    f"Warehouse {wh_id} ({getattr(wh, 'cluster_size', 'unknown')}, "
                    f"serverless={is_serverless}, auto_stop_mins={auto_stop})."
                ),
                evidence_references=[
                    EvidenceReference(
                        source_layer="D5",
                        entity_type="warehouse",
                        entity_id=str(wh_id),
                        summary=f"state={getattr(wh, 'state', 'unknown')}, auto_stop_mins={auto_stop}",
                        observed_at=compute_resp.retrieved_at,
                    )
                ],
                affected_tasks=[],
                affected_clusters=[str(wh_id)],
                affected_paths=[],
                problem_statement=(
                    "Extended warehouse auto-stop windows or classic non-serverless SQL compute increase idle DBU exposure."
                ),
                proposed_change=(
                    "Set auto-stop to 5 minutes and evaluate Serverless 2X-Small / Small sizing against query concurrency."
                ),
                implementation_steps=[
                    "Review peak concurrent queries in system.query.history once approved.",
                    "Set auto_stop_mins=5 after BI stakeholder sign-off.",
                ],
                code_comparison=None,
                estimated_monthly_savings_usd=None,
                savings_basis="Unavailable without verified system.billing.usage and list_prices.",
                estimated_runtime_change=None,
                assumptions=["BI query latency SLA tolerates 5-minute serverless warm-up."],
                risks_and_tradeoffs=[
                    "Shorter auto-stop may incur cold-start delay if classic compute is used."
                ],
                implementation_effort="Low",
                requires_human_approval=True,
                validation_steps=[
                    "Verify warehouse auto_stop_mins=5 in Databricks SQL Warehouses UI."
                ],
                rollback_plan="Restore previous auto_stop_mins configuration.",
                analysis_mode="deterministic_only",
                provider=None,
                model=None,
                prompt_version=None,
                rule_version=RULE_VERSION,
                evidence_version=evidence_version,
                cache_key=f"dbx-opt-010-{wh_id}",
                cache_hit=False,
                generated_at=now,
            )

    # Rule 11: Model Serving & AI Gateway Governance (when billing/usage telemetry is unavailable)
    if cost_resp.billing_coverage != TelemetryCoverageStatus.AVAILABLE:
        rec_id = _make_rec_id("DBX-OPT-011", workspace_id)
        recommendations[rec_id] = OptimizationRecommendation(
            recommendation_id=rec_id,
            rule_id="DBX-OPT-011",
            title="Audit Model Serving & AI Gateway endpoints for scale-to-zero and token attribution",
            category="governance",
            priority="Medium",
            confidence_score=0.9,
            source_type="deterministic",
            job_id=None,
            job_name=None,
            complexity_level=None,
            evidence_summary=(
                "Model Serving endpoint readiness (READY) reflects configuration only; "
                "system.serving.endpoint_usage and system.ai_gateway.usage are required to quantify active tokens or savings."
            ),
            evidence_references=[
                EvidenceReference(
                    source_layer="D5",
                    entity_type="serving_governance",
                    entity_id=workspace_id,
                    summary=f"billing_coverage={cost_resp.billing_coverage.value}",
                    observed_at=cost_resp.retrieved_at,
                )
            ],
            affected_tasks=[],
            affected_clusters=[],
            affected_paths=[],
            problem_statement=(
                "READY serving endpoints cannot be assumed active or cost-free; provisioned throughput endpoints without scale-to-zero incur continuous DBUs."
            ),
            proposed_change=(
                "Verify scale-to-zero settings on non-critical endpoints and approve bounded system.serving.endpoint_usage queries."
            ),
            implementation_steps=[
                "Inspect served_entities scale_to_zero_enabled across discovered endpoints.",
                "Approve Stage 2 system.serving.* and system.ai_gateway.* verification queries.",
            ],
            code_comparison=None,
            estimated_monthly_savings_usd=None,
            savings_basis=savings_basis_unavailable,
            estimated_runtime_change=None,
            assumptions=["Endpoint usage telemetry is available in Unity Catalog system.serving."],
            risks_and_tradeoffs=[
                "Scale-to-zero introduces cold-start latency on infrequent inference calls."
            ],
            implementation_effort="Low",
            requires_human_approval=True,
            validation_steps=[
                "Confirm non-zero vs zero request counts in system.serving.endpoint_usage."
            ],
            rollback_plan="Disable scale-to-zero on latency-critical production endpoints.",
            analysis_mode="deterministic_only",
            provider=None,
            model=None,
            prompt_version=None,
            rule_version=RULE_VERSION,
            evidence_version=evidence_version,
            cache_key=cache_key,
            cache_hit=False,
            generated_at=now,
        )

    ordered = sorted(
        recommendations.values(),
        key=lambda r: (
            {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}[r.priority],
            r.rule_id,
            r.job_id or "",
        ),
    )
    return ordered, standalone_count


class DatabricksOptimizationService:
    """Service coordinating persisted D6 complexity, deterministic rules, and approval-gated Groq AI."""

    def __init__(
        self,
        settings: Settings | None = None,
        groq_provider: GroqOptimizationProvider | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.groq = groq_provider or GroqOptimizationProvider(self.settings)

    def _build_summary(
        self,
        *,
        recommendations: list[OptimizationRecommendation],
        assessments: list[JobComplexityAssessment],
        standalone_excluded: int,
    ) -> OptimizationSummaryMetrics:
        dist: dict[str, int] = {
            "Small": 0,
            "Medium": 0,
            "Large": 0,
            "Insufficient evidence": 0,
        }
        for a in assessments:
            dist[a.complexity_level] = dist.get(a.complexity_level, 0) + 1

        savings_vals = [
            r.estimated_monthly_savings_usd
            for r in recommendations
            if r.estimated_monthly_savings_usd is not None
        ]
        total_savings = round(sum(savings_vals), 2) if savings_vals else None
        if total_savings is None:
            note = (
                "Estimated monthly savings unavailable (null) until billing/pricing "
                "system tables are authorized and ingested."
            )
        else:
            note = (
                f"Sum of evidence-backed recommendation savings across {len(savings_vals)} item(s)."
            )

        return OptimizationSummaryMetrics(
            total_recommendations=len(recommendations),
            deterministic_count=sum(1 for r in recommendations if r.source_type == "deterministic"),
            ai_enriched_count=sum(1 for r in recommendations if r.source_type == "ai_enriched"),
            critical_or_high_count=sum(
                1 for r in recommendations if r.priority in ("Critical", "High")
            ),
            jobs_assessed=len(assessments),
            complexity_distribution=dist,
            standalone_samples_excluded=standalone_excluded,
            estimated_monthly_savings_usd=total_savings,
            savings_availability_note=note,
        )

    def _model_to_assessment(
        self, row: DatabricksComplexityAssessmentModel
    ) -> JobComplexityAssessment:
        return JobComplexityAssessment(
            job_id=row.job_id,
            job_name=row.job_name,
            complexity_level=row.complexity_level,  # type: ignore[arg-type]
            total_score=row.total_score,
            max_possible_score=row.max_possible_score,
            scoring_version=row.scoring_version,
            is_preliminary=row.is_preliminary,
            preliminary_reason=row.preliminary_reason,
            evidence_completeness=row.evidence_completeness,
            dimensions=[
                ComplexityDimensionScore.model_validate(d) for d in (row.dimensions_json or [])
            ],
            missing_signals=list(row.missing_signals_json or []),
            assessed_at=row.assessed_at,
        )

    def _model_to_recommendation(
        self, row: DatabricksOptimizationRecommendationModel
    ) -> OptimizationRecommendation:
        return OptimizationRecommendation(
            recommendation_id=row.recommendation_id,
            rule_id=row.rule_id,
            title=row.title,
            category=row.category,  # type: ignore[arg-type]
            priority=row.priority,  # type: ignore[arg-type]
            confidence_score=row.confidence_score,
            source_type=row.source_type,  # type: ignore[arg-type]
            job_id=row.job_id,
            job_name=row.job_name,
            complexity_level=row.complexity_level,  # type: ignore[arg-type]
            evidence_summary=row.evidence_summary,
            evidence_references=[
                EvidenceReference.model_validate(e) for e in (row.evidence_references_json or [])
            ],
            affected_tasks=list(row.affected_tasks_json or []),
            affected_clusters=list(row.affected_clusters_json or []),
            affected_paths=list(row.affected_paths_json or []),
            problem_statement=row.problem_statement,
            proposed_change=row.proposed_change,
            implementation_steps=list(row.implementation_steps_json or []),
            code_comparison=(
                CodeComparison.model_validate(row.code_comparison_json)
                if row.code_comparison_json
                else None
            ),
            estimated_monthly_savings_usd=row.estimated_monthly_savings_usd,
            savings_basis=row.savings_basis,
            estimated_runtime_change=row.estimated_runtime_change,
            assumptions=list(row.assumptions_json or []),
            risks_and_tradeoffs=list(row.risks_and_tradeoffs_json or []),
            implementation_effort=row.implementation_effort,  # type: ignore[arg-type]
            requires_human_approval=row.requires_human_approval,
            validation_steps=list(row.validation_steps_json or []),
            rollback_plan=row.rollback_plan,
            analysis_mode=row.analysis_mode,  # type: ignore[arg-type]
            provider=row.provider,
            model=row.model,
            prompt_version=row.prompt_version,
            rule_version=row.rule_version,
            evidence_version=row.evidence_version,
            cache_key=row.cache_key,
            cache_hit=row.cache_hit,
            generated_at=row.generated_at,
        )

    def _model_to_invocation(self, row: DatabricksAiInvocationRecordModel) -> AiInvocationRecord:
        return AiInvocationRecord(
            invocation_id=row.invocation_id,
            provider=row.provider,
            model=row.model,
            analysis_mode=row.analysis_mode,  # type: ignore[arg-type]
            prompt_version=row.prompt_version,
            cache_key=row.cache_key,
            cache_hit=row.cache_hit,
            status=row.status,  # type: ignore[arg-type]
            prompt_tokens=row.prompt_tokens,
            completion_tokens=row.completion_tokens,
            total_tokens=row.total_tokens,
            latency_ms=row.latency_ms,
            error_message=row.error_message,
            created_at=row.created_at,
        )

    async def get_persisted_analysis(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        workspace_name: str,
        cloud: str,
        job_id: str | None = None,
    ) -> OptimizationAnalysisResponse:
        """Read persisted D6 assessments, recommendations, and invocations (zero outbound calls)."""
        assess_stmt = select(DatabricksComplexityAssessmentModel).where(
            DatabricksComplexityAssessmentModel.tenant_id == tenant_id,
            DatabricksComplexityAssessmentModel.connection_id == connection_id,
            DatabricksComplexityAssessmentModel.workspace_id == workspace_id,
        )
        rec_stmt = select(DatabricksOptimizationRecommendationModel).where(
            DatabricksOptimizationRecommendationModel.tenant_id == tenant_id,
            DatabricksOptimizationRecommendationModel.connection_id == connection_id,
            DatabricksOptimizationRecommendationModel.workspace_id == workspace_id,
        )
        if job_id is not None:
            assess_stmt = assess_stmt.where(DatabricksComplexityAssessmentModel.job_id == job_id)
            rec_stmt = rec_stmt.where(DatabricksOptimizationRecommendationModel.job_id == job_id)

        assess_rows = (await session.execute(assess_stmt)).scalars().all()
        rec_rows = (await session.execute(rec_stmt)).scalars().all()

        inv_rows = (
            (
                await session.execute(
                    select(DatabricksAiInvocationRecordModel)
                    .where(
                        DatabricksAiInvocationRecordModel.tenant_id == tenant_id,
                        DatabricksAiInvocationRecordModel.connection_id == connection_id,
                        DatabricksAiInvocationRecordModel.workspace_id == workspace_id,
                    )
                    .order_by(DatabricksAiInvocationRecordModel.created_at.desc())
                    .limit(20)
                )
            )
            .scalars()
            .all()
        )

        run_row = (
            await session.execute(
                select(DatabricksOptimizationRunModel)
                .where(
                    DatabricksOptimizationRunModel.tenant_id == tenant_id,
                    DatabricksOptimizationRunModel.connection_id == connection_id,
                    DatabricksOptimizationRunModel.workspace_id == workspace_id,
                )
                .order_by(DatabricksOptimizationRunModel.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

        assessments = [self._model_to_assessment(r) for r in assess_rows]
        recommendations = [self._model_to_recommendation(r) for r in rec_rows]
        invocations = [self._model_to_invocation(r) for r in inv_rows]

        recommendations.sort(
            key=lambda r: (
                {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}[r.priority],
                r.rule_id,
                r.job_id or "",
            )
        )

        standalone_excluded = run_row.standalone_samples_excluded if run_row else 0
        limitations = list(run_row.limitations_json or []) if run_row else []
        evidence_version = run_row.evidence_version if run_row else "not-generated"
        status = "ready" if recommendations or assessments else "not_generated"

        return OptimizationAnalysisResponse(
            connection_id=connection_id,
            workspace_id=workspace_id,
            workspace_name=workspace_name,
            cloud=cloud,
            analysis_status=status,  # type: ignore[arg-type]
            rule_version=RULE_VERSION,
            scoring_version=SCORING_VERSION,
            evidence_version=evidence_version,
            groq_readiness=self.groq.get_readiness(),
            summary=self._build_summary(
                recommendations=recommendations,
                assessments=assessments,
                standalone_excluded=standalone_excluded,
            ),
            complexity_assessments=assessments,
            recommendations=recommendations,
            recent_invocations=invocations,
            generated_at=run_row.created_at if run_row else None,
            data_source="persisted",
            limitations=limitations,
        )

    async def generate_and_persist(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        workspace_name: str,
        cloud: str,
        jobs_resp: JobIntelligenceResponse,
        source_resp: SourceIntelligenceResponse,
        compute_resp: ComputePerformanceResponse,
        cost_resp: CostAnalysisResponse,
    ) -> OptimizationAnalysisResponse:
        """Compute complexity + deterministic recommendations from D3-D5 evidence and persist."""
        now = datetime.now(UTC)
        evidence_version, source_hash = compute_evidence_version(
            jobs_resp, source_resp, compute_resp, cost_resp
        )
        eligible_sources = [r for r in source_resp.records if not r.is_standalone_validation_sample]
        sources_by_job: dict[str, list[SourceRecord]] = {}
        for src in eligible_sources:
            sources_by_job.setdefault(src.job_id, []).append(src)

        assessments: list[JobComplexityAssessment] = []
        assessments_by_job: dict[str, JobComplexityAssessment] = {}
        for job in jobs_resp.jobs:
            assessment = assess_job_complexity(
                job=job,
                job_sources=sources_by_job.get(job.job_id, []),
                cost_resp=cost_resp,
                now=now,
            )
            assessments.append(assessment)
            assessments_by_job[job.job_id] = assessment

        recommendations, standalone_excluded = generate_deterministic_recommendations(
            tenant_id=tenant_id,
            connection_id=connection_id,
            workspace_id=workspace_id,
            jobs_resp=jobs_resp,
            source_resp=source_resp,
            compute_resp=compute_resp,
            cost_resp=cost_resp,
            assessments_by_job=assessments_by_job,
            evidence_version=evidence_version,
            source_hash=source_hash,
            now=now,
        )

        # Upsert complexity assessments
        for a in assessments:
            existing = (
                await session.execute(
                    select(DatabricksComplexityAssessmentModel).where(
                        DatabricksComplexityAssessmentModel.tenant_id == tenant_id,
                        DatabricksComplexityAssessmentModel.connection_id == connection_id,
                        DatabricksComplexityAssessmentModel.workspace_id == workspace_id,
                        DatabricksComplexityAssessmentModel.job_id == a.job_id,
                    )
                )
            ).scalar_one_or_none()
            dims_json = [d.model_dump(mode="json") for d in a.dimensions]
            if existing is None:
                session.add(
                    DatabricksComplexityAssessmentModel(
                        tenant_id=tenant_id,
                        connection_id=connection_id,
                        workspace_id=workspace_id,
                        job_id=a.job_id,
                        job_name=a.job_name,
                        complexity_level=a.complexity_level,
                        total_score=a.total_score,
                        max_possible_score=a.max_possible_score,
                        scoring_version=a.scoring_version,
                        is_preliminary=a.is_preliminary,
                        preliminary_reason=a.preliminary_reason,
                        evidence_completeness=a.evidence_completeness,
                        dimensions_json=dims_json,
                        missing_signals_json=a.missing_signals,
                        assessed_at=a.assessed_at,
                    )
                )
            else:
                existing.job_name = a.job_name
                existing.complexity_level = a.complexity_level
                existing.total_score = a.total_score
                existing.scoring_version = a.scoring_version
                existing.is_preliminary = a.is_preliminary
                existing.preliminary_reason = a.preliminary_reason
                existing.evidence_completeness = a.evidence_completeness
                existing.dimensions_json = dims_json
                existing.missing_signals_json = a.missing_signals
                existing.assessed_at = a.assessed_at

        # Upsert recommendations
        await self._upsert_recommendations(
            session=session,
            tenant_id=tenant_id,
            connection_id=connection_id,
            workspace_id=workspace_id,
            recommendations=recommendations,
        )

        limitations: list[str] = []
        if cost_resp.billing_coverage != TelemetryCoverageStatus.AVAILABLE:
            limitations.append(
                "Billing/pricing system tables unavailable; estimated_monthly_savings_usd remains null."
            )
        if standalone_excluded > 0:
            limitations.append(
                f"Excluded {standalone_excluded} standalone validation sample(s) from job optimization recommendations."
            )

        run_key = f"{connection_id}:{workspace_id}:{evidence_version}:{uuid.uuid4().hex[:8]}"
        session.add(
            DatabricksOptimizationRunModel(
                tenant_id=tenant_id,
                connection_id=connection_id,
                workspace_id=workspace_id,
                run_key=run_key,
                analysis_mode="deterministic_only",
                rule_version=RULE_VERSION,
                scoring_version=SCORING_VERSION,
                evidence_version=evidence_version,
                source_hash=source_hash,
                recommendation_count=len(recommendations),
                standalone_samples_excluded=standalone_excluded,
                limitations_json=limitations,
            )
        )
        await session.flush()

        persisted = await self.get_persisted_analysis(
            session,
            tenant_id=tenant_id,
            connection_id=connection_id,
            workspace_id=workspace_id,
            workspace_name=workspace_name,
            cloud=cloud,
        )
        persisted.data_source = "generated_now"
        return persisted

    async def _upsert_recommendations(
        self,
        *,
        session: AsyncSession,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        recommendations: list[OptimizationRecommendation],
    ) -> None:
        for rec in recommendations:
            existing = (
                await session.execute(
                    select(DatabricksOptimizationRecommendationModel).where(
                        DatabricksOptimizationRecommendationModel.tenant_id == tenant_id,
                        DatabricksOptimizationRecommendationModel.connection_id == connection_id,
                        DatabricksOptimizationRecommendationModel.workspace_id == workspace_id,
                        DatabricksOptimizationRecommendationModel.recommendation_id
                        == rec.recommendation_id,
                    )
                )
            ).scalar_one_or_none()
            ev_json = [e.model_dump(mode="json") for e in rec.evidence_references]
            code_json = rec.code_comparison.model_dump(mode="json") if rec.code_comparison else None
            if existing is None:
                session.add(
                    DatabricksOptimizationRecommendationModel(
                        tenant_id=tenant_id,
                        connection_id=connection_id,
                        workspace_id=workspace_id,
                        recommendation_id=rec.recommendation_id,
                        rule_id=rec.rule_id,
                        title=rec.title,
                        category=rec.category,
                        priority=rec.priority,
                        confidence_score=rec.confidence_score,
                        source_type=rec.source_type,
                        job_id=rec.job_id,
                        job_name=rec.job_name,
                        complexity_level=rec.complexity_level,
                        evidence_summary=rec.evidence_summary,
                        evidence_references_json=ev_json,
                        affected_tasks_json=rec.affected_tasks,
                        affected_clusters_json=rec.affected_clusters,
                        affected_paths_json=rec.affected_paths,
                        problem_statement=rec.problem_statement,
                        proposed_change=rec.proposed_change,
                        implementation_steps_json=rec.implementation_steps,
                        code_comparison_json=code_json,
                        estimated_monthly_savings_usd=rec.estimated_monthly_savings_usd,
                        savings_basis=rec.savings_basis,
                        estimated_runtime_change=rec.estimated_runtime_change,
                        assumptions_json=rec.assumptions,
                        risks_and_tradeoffs_json=rec.risks_and_tradeoffs,
                        implementation_effort=rec.implementation_effort,
                        requires_human_approval=rec.requires_human_approval,
                        validation_steps_json=rec.validation_steps,
                        rollback_plan=rec.rollback_plan,
                        analysis_mode=rec.analysis_mode,
                        provider=rec.provider,
                        model=rec.model,
                        prompt_version=rec.prompt_version,
                        rule_version=rec.rule_version,
                        evidence_version=rec.evidence_version,
                        cache_key=rec.cache_key,
                        cache_hit=rec.cache_hit,
                        generated_at=rec.generated_at,
                    )
                )
            else:
                existing.title = rec.title
                existing.priority = rec.priority
                existing.confidence_score = rec.confidence_score
                existing.source_type = rec.source_type
                existing.complexity_level = rec.complexity_level
                existing.evidence_summary = rec.evidence_summary
                existing.evidence_references_json = ev_json
                existing.problem_statement = rec.problem_statement
                existing.proposed_change = rec.proposed_change
                existing.implementation_steps_json = rec.implementation_steps
                existing.code_comparison_json = code_json
                existing.estimated_monthly_savings_usd = rec.estimated_monthly_savings_usd
                existing.savings_basis = rec.savings_basis
                existing.estimated_runtime_change = rec.estimated_runtime_change
                existing.risks_and_tradeoffs_json = rec.risks_and_tradeoffs
                existing.validation_steps_json = rec.validation_steps
                existing.rollback_plan = rec.rollback_plan
                existing.analysis_mode = rec.analysis_mode
                existing.provider = rec.provider
                existing.model = rec.model
                existing.prompt_version = rec.prompt_version
                existing.evidence_version = rec.evidence_version
                existing.cache_key = rec.cache_key
                existing.cache_hit = rec.cache_hit
                existing.generated_at = rec.generated_at

    async def enrich_with_groq(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        workspace_name: str,
        cloud: str,
        request: EnrichOptimizationRequest,
        jobs_resp: JobIntelligenceResponse,
        source_resp: SourceIntelligenceResponse,
        compute_resp: ComputePerformanceResponse,
        cost_resp: CostAnalysisResponse,
    ) -> OptimizationAnalysisResponse:
        """Approval-gated Groq enrichment with cache lookup and anti-hallucination validation."""
        if not request.human_approved:
            raise ValueError(
                "Explicit human approval (human_approved=true) is required before AI enrichment."
            )

        # Ensure deterministic baseline exists first
        current = await self.get_persisted_analysis(
            session,
            tenant_id=tenant_id,
            connection_id=connection_id,
            workspace_id=workspace_id,
            workspace_name=workspace_name,
            cloud=cloud,
        )
        if not current.recommendations:
            current = await self.generate_and_persist(
                session,
                tenant_id=tenant_id,
                connection_id=connection_id,
                workspace_id=workspace_id,
                workspace_name=workspace_name,
                cloud=cloud,
                jobs_resp=jobs_resp,
                source_resp=source_resp,
                compute_resp=compute_resp,
                cost_resp=cost_resp,
            )

        model = self.groq.assert_ready(
            analysis_mode=request.analysis_mode,
            requested_model=request.model,
        )
        evidence_version, source_hash = compute_evidence_version(
            jobs_resp, source_resp, compute_resp, cost_resp
        )
        cache_key = build_cache_key(
            tenant_id=tenant_id,
            connection_id=connection_id,
            workspace_id=workspace_id,
            source_hash=source_hash,
            evidence_version=evidence_version,
            rule_version=RULE_VERSION,
            prompt_version=PROMPT_VERSION,
            model=model,
            analysis_mode=request.analysis_mode,
        )

        # Cache hit check
        cached_recs = [
            r
            for r in current.recommendations
            if r.cache_key == cache_key and r.source_type == "ai_enriched"
        ]
        if cached_recs:
            session.add(
                DatabricksAiInvocationRecordModel(
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    invocation_id=f"inv-{uuid.uuid4().hex[:12]}",
                    provider="groq",
                    model=model,
                    analysis_mode=request.analysis_mode,
                    prompt_version=PROMPT_VERSION,
                    cache_key=cache_key,
                    cache_hit=True,
                    status="cached",
                    human_approved=True,
                    approval_note=request.approval_note,
                )
            )
            await session.flush()
            current.data_source = "persisted"
            return current

        # Verify source_hashes if Mode B source_assisted
        eligible_sources = [r for r in source_resp.records if not r.is_standalone_validation_sample]
        if request.analysis_mode == "source_assisted":
            if not request.source_hashes:
                raise ValueError(
                    "Mode B (source_assisted) requires explicit source_hashes verification."
                )
            by_key = {f"{r.job_id}:{r.task_key}": r for r in eligible_sources}
            for task_ref, expected_hash in request.source_hashes.items():
                rec = by_key.get(task_ref)
                if rec is None or rec.sha256_content_hash != expected_hash:
                    raise ValueError(f"Source hash verification failed for '{task_ref}'.")

        target_recs = current.recommendations
        if request.job_ids:
            allowed_jobs = set(request.job_ids)
            target_recs = [r for r in target_recs if r.job_id in allowed_jobs or r.job_id is None]

        evidence_bundle: dict[str, Any] = {
            "workspace_id": workspace_id,
            "cloud": cloud,
            "billing_available": cost_resp.billing_coverage == TelemetryCoverageStatus.AVAILABLE,
            "recommendations": [
                {
                    "recommendation_id": r.recommendation_id,
                    "job_id": r.job_id,
                    "job_name": r.job_name,
                    "title": r.title,
                    "evidence_summary": r.evidence_summary,
                    "problem_statement": r.problem_statement,
                    "proposed_change": r.proposed_change,
                }
                for r in target_recs
            ],
        }
        if request.analysis_mode == "source_assisted":
            evidence_bundle["redacted_source_findings"] = [
                {
                    "job_id": r.job_id,
                    "task_key": r.task_key,
                    "path": r.normalized_path or r.original_path,
                    "sha256": r.sha256_content_hash,
                    "findings": [
                        {
                            "title": f.observed_pattern,
                            "snippet": redact_secrets(f.sanitized_evidence),
                        }
                        for f in r.findings
                    ],
                }
                for r in eligible_sources
                if r.accessibility_status == SourceAccessStatus.SOURCE_ACCESSIBLE
            ]

        try:
            result = await self.groq.enrich_recommendations(
                evidence_bundle=evidence_bundle,
                analysis_mode=request.analysis_mode,
                requested_model=model,
            )
        except GroqProviderError as exc:
            session.add(
                DatabricksAiInvocationRecordModel(
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    invocation_id=f"inv-{uuid.uuid4().hex[:12]}",
                    provider="groq",
                    model=model,
                    analysis_mode=request.analysis_mode,
                    prompt_version=PROMPT_VERSION,
                    cache_key=cache_key,
                    cache_hit=False,
                    status="failed",
                    human_approved=True,
                    approval_note=request.approval_note,
                    error_message=redact_secrets(str(exc)),
                )
            )
            await session.flush()
            raise

        # Anti-hallucination validation against backend evidence
        known_rec_ids = {r.recommendation_id for r in target_recs}
        known_job_ids = {j.job_id for j in jobs_resp.jobs}
        billing_available = cost_resp.billing_coverage == TelemetryCoverageStatus.AVAILABLE

        for item in result.payload.enrichments:
            if item.recommendation_id not in known_rec_ids:
                raise ValueError(
                    f"Groq returned unknown recommendation_id '{item.recommendation_id}'."
                )
            if item.job_id is not None and item.job_id not in known_job_ids:
                raise ValueError(f"Groq returned hallucinated job_id '{item.job_id}'.")
            if not billing_available and item.estimated_monthly_savings_usd is not None:
                raise ValueError(
                    "Groq fabricated estimated_monthly_savings_usd while billing telemetry is unavailable."
                )

        enrichment_map = {e.recommendation_id: e for e in result.payload.enrichments}
        now = datetime.now(UTC)
        updated_recs: list[OptimizationRecommendation] = []
        for rec in current.recommendations:  # type: ignore[assignment]
            enr = enrichment_map.get(rec.recommendation_id)  # type: ignore[union-attr]
            if enr is None:
                updated_recs.append(rec)  # type: ignore[arg-type]
                continue
            code_comp = rec.code_comparison  # type: ignore[union-attr]
            if code_comp and enr.after_snippet and request.analysis_mode == "source_assisted":
                code_comp = CodeComparison(
                    file_path=code_comp.file_path,
                    before_snippet=code_comp.before_snippet,
                    after_snippet=redact_secrets(enr.after_snippet),
                    language=code_comp.language,
                    is_redacted=True,
                    source_hash=code_comp.source_hash,
                )
            updated_recs.append(
                rec.model_copy(  # type: ignore[union-attr, arg-type]
                    update={
                        "source_type": "ai_enriched",
                        "proposed_change": enr.proposed_change_refinement,
                        "implementation_steps": enr.implementation_steps
                        or rec.implementation_steps,  # type: ignore[union-attr]
                        "risks_and_tradeoffs": enr.risks_and_tradeoffs or rec.risks_and_tradeoffs,  # type: ignore[union-attr]
                        "validation_steps": enr.validation_steps or rec.validation_steps,  # type: ignore[union-attr]
                        "rollback_plan": enr.rollback_plan or rec.rollback_plan,  # type: ignore[union-attr]
                        "confidence_score": enr.confidence_score,
                        "estimated_monthly_savings_usd": (
                            enr.estimated_monthly_savings_usd if billing_available else None
                        ),
                        "estimated_runtime_change": enr.estimated_runtime_change,
                        "code_comparison": code_comp,
                        "analysis_mode": request.analysis_mode,
                        "provider": "groq",
                        "model": result.model,
                        "prompt_version": result.prompt_version,
                        "cache_key": cache_key,
                        "cache_hit": False,
                        "generated_at": now,
                    }
                )
            )

        await self._upsert_recommendations(
            session=session,
            tenant_id=tenant_id,
            connection_id=connection_id,
            workspace_id=workspace_id,
            recommendations=updated_recs,
        )
        session.add(
            DatabricksAiInvocationRecordModel(
                tenant_id=tenant_id,
                connection_id=connection_id,
                workspace_id=workspace_id,
                invocation_id=f"inv-{uuid.uuid4().hex[:12]}",
                provider="groq",
                model=result.model,
                analysis_mode=request.analysis_mode,
                prompt_version=result.prompt_version,
                cache_key=cache_key,
                cache_hit=False,
                status="succeeded",
                human_approved=True,
                approval_note=request.approval_note,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                total_tokens=result.total_tokens,
                latency_ms=result.latency_ms,
            )
        )
        await session.flush()

        refreshed = await self.get_persisted_analysis(
            session,
            tenant_id=tenant_id,
            connection_id=connection_id,
            workspace_id=workspace_id,
            workspace_name=workspace_name,
            cloud=cloud,
        )
        refreshed.data_source = "ai_enriched_now"
        return refreshed

    async def get_optimization_roadmap(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        connection_id: str,
        workspace_id: str,
        workspace_name: str,
        cloud: str,
        cost_resp: CostAnalysisResponse,
        job_id: str | None = None,
    ) -> OptimizationRoadmapResponse:
        """Build Phase D7 Financial Benefits & Phased Optimization Roadmap from persisted D5/D6 state."""
        persisted = await self.get_persisted_analysis(
            session,
            tenant_id=tenant_id,
            connection_id=connection_id,
            workspace_id=workspace_id,
            workspace_name=workspace_name,
            cloud=cloud,
            job_id=job_id,
        )
        billing_available = cost_resp.billing_coverage == TelemetryCoverageStatus.AVAILABLE
        pricing_available = cost_resp.pricing_coverage == TelemetryCoverageStatus.AVAILABLE

        priority_weight = {"Critical": 4.0, "High": 3.0, "Medium": 2.0, "Low": 1.0}
        effort_divisor = {"Low": 1.0, "Medium": 2.0, "High": 3.5}

        def _phase_savings(items: list[RoadmapItem]) -> float | None:
            if not billing_available:
                return None
            vals = [
                i.estimated_monthly_savings_usd
                for i in items
                if i.estimated_monthly_savings_usd is not None
            ]
            return round(sum(vals), 2) if vals else None

        if job_id is not None:
            job_buckets: dict[RoadmapPhaseId, list[RoadmapItem]] = {
                "immediate_improvements": [],
                "medium_effort_improvements": [],
                "strategic_improvements": [],
                "access_dependent_investigations": [],
            }
            for rec in persisted.recommendations:
                p_w = priority_weight.get(rec.priority, 1.0)
                e_d = effort_divisor.get(rec.implementation_effort, 2.0)
                roi_score = round((p_w * rec.confidence_score) / e_d, 2)
                if rec.category in ("governance", "observability") or rec.rule_id == "DBX-OPT-007":
                    target_phase: RoadmapPhaseId = "access_dependent_investigations"
                elif rec.implementation_effort == "Low":
                    target_phase = "immediate_improvements"
                elif rec.implementation_effort == "Medium":
                    target_phase = "medium_effort_improvements"
                else:
                    target_phase = "strategic_improvements"

                job_buckets[target_phase].append(
                    RoadmapItem(
                        recommendation_id=rec.recommendation_id,
                        rule_id=rec.rule_id,
                        title=rec.title,
                        job_id=rec.job_id,
                        job_name=rec.job_name,
                        category=rec.category,
                        priority=rec.priority,
                        implementation_effort=rec.implementation_effort,
                        complexity_level=rec.complexity_level,
                        roi_rank_score=roi_score,
                        estimated_monthly_savings_usd=rec.estimated_monthly_savings_usd
                        if billing_available
                        else None,
                        savings_methodology=rec.savings_basis,
                        assumptions=rec.assumptions,
                        requires_human_approval=rec.requires_human_approval,
                        validation_steps=rec.validation_steps,
                    )
                )
            for phase_items in job_buckets.values():
                phase_items.sort(key=lambda item: (-item.roi_rank_score, item.rule_id))

            phases = [
                RoadmapPhase(
                    phase_id="immediate_improvements",
                    phase_name="Immediate improvements",
                    target_window="Immediate",
                    description="Low-effort configuration and guardrail improvements ready for staging validation.",
                    item_count=len(job_buckets["immediate_improvements"]),
                    estimated_monthly_savings_usd=_phase_savings(
                        job_buckets["immediate_improvements"]
                    ),
                    items=job_buckets["immediate_improvements"],
                ),
                RoadmapPhase(
                    phase_id="medium_effort_improvements",
                    phase_name="Medium-effort improvements",
                    target_window="Near-term",
                    description="Compute architecture, code quality, and reliability improvements requiring targeted testing.",
                    item_count=len(job_buckets["medium_effort_improvements"]),
                    estimated_monthly_savings_usd=_phase_savings(
                        job_buckets["medium_effort_improvements"]
                    ),
                    items=job_buckets["medium_effort_improvements"],
                ),
                RoadmapPhase(
                    phase_id="strategic_improvements",
                    phase_name="Strategic improvements",
                    target_window="Planned",
                    description="Higher-effort pipeline refactoring or architectural modernization.",
                    item_count=len(job_buckets["strategic_improvements"]),
                    estimated_monthly_savings_usd=_phase_savings(
                        job_buckets["strategic_improvements"]
                    ),
                    items=job_buckets["strategic_improvements"],
                ),
                RoadmapPhase(
                    phase_id="access_dependent_investigations",
                    phase_name="Access-dependent investigations",
                    target_window="Blocked on access",
                    description="Investigations requiring additional read-only source, repo, or telemetry permissions.",
                    item_count=len(job_buckets["access_dependent_investigations"]),
                    estimated_monthly_savings_usd=_phase_savings(
                        job_buckets["access_dependent_investigations"]
                    ),
                    items=job_buckets["access_dependent_investigations"],
                ),
            ]
        else:
            buckets: dict[RoadmapPhaseId, list[RoadmapItem]] = {
                "phase_1_quick_wins": [],
                "phase_2_compute_reliability": [],
                "phase_3_code_modernization": [],
            }

            for rec in persisted.recommendations:
                p_w = priority_weight.get(rec.priority, 1.0)
                e_d = effort_divisor.get(rec.implementation_effort, 2.0)
                roi_score = round((p_w * rec.confidence_score) / e_d, 2)

                if rec.category == "code_quality" or rec.implementation_effort == "High":
                    phase_id: RoadmapPhaseId = "phase_3_code_modernization"
                elif rec.implementation_effort == "Low" and rec.category in (
                    "observability",
                    "governance",
                    "reliability",
                ):
                    phase_id = "phase_1_quick_wins"
                elif rec.implementation_effort == "Low" and rec.priority in ("Critical", "High"):
                    phase_id = "phase_1_quick_wins"
                else:
                    phase_id = "phase_2_compute_reliability"

                savings_val = rec.estimated_monthly_savings_usd if billing_available else None
                buckets[phase_id].append(
                    RoadmapItem(
                        recommendation_id=rec.recommendation_id,
                        rule_id=rec.rule_id,
                        title=rec.title,
                        job_id=rec.job_id,
                        job_name=rec.job_name,
                        category=rec.category,
                        priority=rec.priority,
                        implementation_effort=rec.implementation_effort,
                        complexity_level=rec.complexity_level,
                        roi_rank_score=roi_score,
                        estimated_monthly_savings_usd=savings_val,
                        savings_methodology=rec.savings_basis,
                        assumptions=rec.assumptions,
                        requires_human_approval=rec.requires_human_approval,
                        validation_steps=rec.validation_steps,
                    )
                )

            for phase_items in buckets.values():
                phase_items.sort(key=lambda item: (-item.roi_rank_score, item.rule_id))

            phases = [
                RoadmapPhase(
                    phase_id="phase_1_quick_wins",
                    phase_name="Phase 1 — Quick Wins & Governance",
                    target_window="Week 1 (Immediate)",
                    description="Low-effort governance, system table permissioning, timeout/retry guardrails, and high-priority quick wins.",
                    item_count=len(buckets["phase_1_quick_wins"]),
                    estimated_monthly_savings_usd=_phase_savings(buckets["phase_1_quick_wins"]),
                    items=buckets["phase_1_quick_wins"],
                ),
                RoadmapPhase(
                    phase_id="phase_2_compute_reliability",
                    phase_name="Phase 2 — Compute & Reliability Tuning",
                    target_window="Weeks 2–3",
                    description="Cluster autoscaling, Spot fallback evaluation, all-purpose to job compute migration, and failure-outlier triage.",
                    item_count=len(buckets["phase_2_compute_reliability"]),
                    estimated_monthly_savings_usd=_phase_savings(
                        buckets["phase_2_compute_reliability"]
                    ),
                    items=buckets["phase_2_compute_reliability"],
                ),
                RoadmapPhase(
                    phase_id="phase_3_code_modernization",
                    phase_name="Phase 3 — Code Refactor & Modernization",
                    target_window="Weeks 4–6",
                    description="Spark/SQL anti-pattern refactoring, wheel/repo modernization, and complex pipeline re-architecture.",
                    item_count=len(buckets["phase_3_code_modernization"]),
                    estimated_monthly_savings_usd=_phase_savings(
                        buckets["phase_3_code_modernization"]
                    ),
                    items=buckets["phase_3_code_modernization"],
                ),
            ]

        all_savings = [
            i.estimated_monthly_savings_usd
            for p in phases
            for i in p.items
            if i.estimated_monthly_savings_usd is not None
        ]
        total_monthly = round(sum(all_savings), 2) if (billing_available and all_savings) else None
        total_annual = round(total_monthly * 12, 2) if total_monthly is not None else None

        non_fab_notice = (
            "Monthly and annual dollar savings are strictly null because billing/pricing system tables "
            "(system.billing.usage and system.billing.list_prices) are not yet authorized/ingested. "
            "Savings will be computed deterministically once approved SQL ingestion is active."
            if not billing_available
            else "Savings figures reflect evidence-backed DBU and catalog pricing calculations."
        )

        return OptimizationRoadmapResponse(
            connection_id=connection_id,
            workspace_id=workspace_id,
            workspace_name=workspace_name,
            cloud=cloud,
            analysis_status="ready" if persisted.recommendations else "not_generated",
            financial_benefits=FinancialBenefitsSummary(
                billing_telemetry_available=billing_available,
                pricing_telemetry_available=pricing_available,
                total_estimated_monthly_savings_usd=total_monthly,
                total_estimated_annual_savings_usd=total_annual,
                non_fabrication_notice=non_fab_notice,
                methodology="ROI rank = (priority_weight * confidence_score) / effort_divisor; dollar savings require live DBU * catalog list_price attribution.",
                assumptions=[
                    "All infrastructure and job configuration changes require explicit human approval.",
                    "Zero automated resource mutations or cluster startups are performed.",
                ],
            ),
            phases=phases,
            total_items=len(persisted.recommendations),
            generated_at=persisted.generated_at,
            data_source="computed_from_persisted",
        )
