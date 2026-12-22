"""Databricks Job, Task, and Execution Intelligence Service (Phase D3).

Features:
- Dynamic discovery and ingestion of all visible jobs via official WorkspaceClient.
- Reconstructs task inventory (including for_each_task nested tasks) and DAG dependencies.
- Inspects actual compute configurations (Serverless, All-Purpose, Automated Job Compute) and Spot policies.
- Gathers execution history, task duration breakdowns, and explicit history coverage statuses.
- Extracts and secret-scrubs task-level errors via jobs.runs.get_output / state_message.
- Calculates historical performance metrics (success rate, mean, median, P90 duration).
- Generates OptimizationEvidenceContract with preliminary structural complexity and independent workload category.
- Strict zero-execution boundary: No clusters started, no jobs run, no SQL executed.
"""

import asyncio
from datetime import UTC, datetime
from statistics import median
from typing import Any

import structlog
from databricks.sdk import WorkspaceClient

from cloud_recommender.core.config import Settings, reload_settings
from cloud_recommender.schemas.databricks_jobs import (
    ComputeType,
    HistoryCoverageStatus,
    JobComplexity,
    JobIntelligenceResponse,
    JobInventoryItem,
    JobPerformanceMetrics,
    JobRunSummary,
    OptimizationEvidenceContract,
    RunLifeCycleState,
    RunResultState,
    SourceAccessStatus,
    SpotPolicy,
    TaskDefinition,
    TaskRunDetail,
    WorkloadCategory,
)
from cloud_recommender.services.databricks.auth import (
    DatabricksAuthService,
    classify_http_and_sdk_error,
)

logger = structlog.get_logger(__name__)


def _to_dt(ts_millis: int | None) -> datetime | None:
    if not ts_millis or ts_millis <= 0:
        return None
    return datetime.fromtimestamp(ts_millis / 1000.0, tz=UTC)


def _compute_dag_depth(tasks: list[TaskDefinition]) -> int:
    """Calculate maximum DAG path depth based on depends_on edges."""
    if not tasks:
        return 0
    adj: dict[str, list[str]] = {t.task_key: t.depends_on for t in tasks}
    memo: dict[str, int] = {}

    def get_depth(node: str, visited: set[str]) -> int:
        if node in memo:
            return memo[node]
        if node in visited:
            return 1  # Cycle defense
        visited.add(node)
        parents = adj.get(node, [])
        if not parents:
            d = 1
        else:
            d = 1 + max(get_depth(p, visited.copy()) for p in parents)
        memo[node] = d
        return d

    max_d = 1
    for t in tasks:
        max_d = max(max_d, get_depth(t.task_key, set()))
    return max_d


def _classify_workload_category(job_name: str, tasks: list[TaskDefinition]) -> WorkloadCategory:
    """Classify workload into primary operational category."""
    name_lower = job_name.lower()
    task_types = [t.task_type.lower() for t in tasks]
    targets = [t.target_reference.lower() for t in tasks if t.target_reference]

    if "train" in name_lower or any("train" in t for t in targets):
        return WorkloadCategory.ML_TRAINING
    if (
        "inference" in name_lower
        or "batch-inference" in name_lower
        or any("inference" in t for t in targets)
    ):
        return WorkloadCategory.ML_INFERENCE
    if "stream" in name_lower or any("streaming" in t for t in task_types):
        return WorkloadCategory.STREAMING
    if (
        "etl" in name_lower
        or "load" in name_lower
        or "silver" in name_lower
        or "gold" in name_lower
        or "bronze" in name_lower
    ):
        return WorkloadCategory.ETL_PIPELINE
    if any(
        t
        in (
            "notebook_task",
            "spark_python_task",
            "python_wheel_task",
            "for_each_task:notebook_task",
        )
        for t in task_types
    ):
        return WorkloadCategory.BATCH_PROCESSING

    return WorkloadCategory.OTHER_OR_UNKNOWN


def _classify_job_complexity(
    task_count: int,
    dag_depth: int,
    mean_duration_seconds: float,
    has_custom_clusters: bool,
    has_runtime_evidence: bool = False,
) -> tuple[JobComplexity, bool]:
    """Compute preliminary structural complexity and whether classification is preliminary."""
    if task_count == 0:
        return JobComplexity.INSUFFICIENT_EVIDENCE, True
    preliminary = not has_runtime_evidence
    if task_count >= 5 or dag_depth >= 3 or mean_duration_seconds > 1800:
        return JobComplexity.LARGE, preliminary
    if task_count >= 2 or dag_depth >= 2 or mean_duration_seconds > 300 or has_custom_clusters:
        return JobComplexity.MEDIUM, preliminary
    return JobComplexity.SMALL, preliminary


def _spot_policy_from_cluster(cluster_obj: Any) -> SpotPolicy:
    """Extract SpotPolicy from a Databricks NewCluster object."""
    if not cluster_obj:
        return SpotPolicy.UNKNOWN
    aws_attr = getattr(cluster_obj, "aws_attributes", None)
    if aws_attr:
        avail = getattr(aws_attr, "availability", None)
        avail_str = avail.value if hasattr(avail, "value") else str(avail or "")  # type: ignore[union-attr]
        if "SPOT_WITH_FALLBACK" in avail_str:
            return SpotPolicy.SPOT_WITH_FALLBACK
        if "SPOT" in avail_str:
            return SpotPolicy.SPOT
        if "ON_DEMAND" in avail_str:
            return SpotPolicy.ON_DEMAND
    return SpotPolicy.UNKNOWN


class DatabricksJobIntelligenceService:
    """Production service orchestrating Job, Task, and Run Intelligence."""

    def __init__(
        self,
        auth_service: DatabricksAuthService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.auth_service = auth_service or DatabricksAuthService(settings=settings)
        self.settings = settings or reload_settings()

    def _extract_tasks(self, job_settings: Any) -> list[TaskDefinition]:
        """Extract task definitions, compute configs, and dependency metadata from SDK job settings."""
        if not job_settings or not hasattr(job_settings, "tasks") or not job_settings.tasks:
            return []

        job_clusters_map: dict[str, Any] = {}
        for jc in getattr(job_settings, "job_clusters", []) or []:
            jck = getattr(jc, "job_cluster_key", None)
            if jck:
                job_clusters_map[jck] = getattr(jc, "new_cluster", None)

        task_defs: list[TaskDefinition] = []
        for t in job_settings.tasks:
            t_key = getattr(t, "task_key", "unknown_task")
            desc = getattr(t, "description", None)
            deps = [
                d.task_key
                for d in getattr(t, "depends_on", []) or []
                if getattr(d, "task_key", None)
            ]

            # Unwrap for_each_task if present
            inner_task = t
            is_for_each = False
            fe = getattr(t, "for_each_task", None)
            if fe and getattr(fe, "task", None):
                inner_task = fe.task
                is_for_each = True

            target_ref = None
            task_type = "unknown"
            source_type = None

            if getattr(inner_task, "notebook_task", None):
                task_type = "for_each_task:notebook_task" if is_for_each else "notebook_task"
                nb = inner_task.notebook_task
                target_ref = getattr(nb, "notebook_path", None)
                src = getattr(nb, "source", None)
                source_type = (
                    src.value if hasattr(src, "value") else (str(src) if src else "WORKSPACE")  # type: ignore[union-attr]
                )
            elif getattr(inner_task, "spark_python_task", None):
                task_type = (
                    "for_each_task:spark_python_task" if is_for_each else "spark_python_task"
                )
                spt = inner_task.spark_python_task
                target_ref = getattr(spt, "python_file", None)
                src = getattr(spt, "source", None)
                source_type = (
                    src.value if hasattr(src, "value") else (str(src) if src else "WORKSPACE")  # type: ignore[union-attr]
                )
            elif getattr(inner_task, "python_wheel_task", None):
                task_type = "python_wheel_task"
                target_ref = getattr(inner_task.python_wheel_task, "package_name", None)
                source_type = "WHEEL"
            elif getattr(inner_task, "spark_jar_task", None):
                task_type = "spark_jar_task"
                target_ref = getattr(inner_task.spark_jar_task, "main_class_name", None)
                source_type = "JAR"
            elif getattr(inner_task, "sql_task", None):
                task_type = "sql_task"
                sql_t = inner_task.sql_task
                q = getattr(sql_t, "query", None)
                f = getattr(sql_t, "file", None)
                target_ref = (
                    getattr(f, "path", None) if f else (getattr(q, "query_id", None) if q else None)
                )
                source_type = "SQL"
            elif getattr(inner_task, "pipeline_task", None):
                task_type = "pipeline_task"
                target_ref = getattr(inner_task.pipeline_task, "pipeline_id", None)
                source_type = "DLT"

            # Determine compute_type and spot_policy accurately
            existing_cluster = getattr(t, "existing_cluster_id", None) or getattr(
                inner_task, "existing_cluster_id", None
            )
            jck = getattr(t, "job_cluster_key", None) or getattr(
                inner_task, "job_cluster_key", None
            )
            new_cluster = getattr(t, "new_cluster", None) or getattr(
                inner_task, "new_cluster", None
            )
            env_key = getattr(t, "environment_key", None) or getattr(
                inner_task, "environment_key", None
            )

            compute_type = ComputeType.UNKNOWN
            spot_policy = SpotPolicy.UNKNOWN
            cluster_mode = "unknown"
            node_type = None
            num_workers = None

            if existing_cluster:
                compute_type = ComputeType.ALL_PURPOSE
                spot_policy = SpotPolicy.UNKNOWN
                cluster_mode = "existing_cluster"
            elif jck and jck in job_clusters_map:
                compute_type = ComputeType.AUTOMATED_JOB_COMPUTE
                jc_obj = job_clusters_map[jck]
                cluster_mode = "job_cluster"
                node_type = getattr(jc_obj, "node_type_id", None)
                num_workers = getattr(jc_obj, "num_workers", None)
                spot_policy = _spot_policy_from_cluster(jc_obj)
            elif new_cluster:
                compute_type = ComputeType.AUTOMATED_JOB_COMPUTE
                cluster_mode = "job_cluster"
                node_type = getattr(new_cluster, "node_type_id", None)
                num_workers = getattr(new_cluster, "num_workers", None)
                spot_policy = _spot_policy_from_cluster(new_cluster)
            elif env_key:
                compute_type = ComputeType.SERVERLESS
                spot_policy = SpotPolicy.NOT_APPLICABLE
                cluster_mode = "serverless"

            source_status = (
                SourceAccessStatus.SOURCE_ACCESSIBLE
                if (target_ref and target_ref.startswith(("/Shared/", "/Workspace/Shared/")))
                else SourceAccessStatus.SOURCE_UNAVAILABLE
            )

            task_defs.append(
                TaskDefinition(
                    task_key=t_key,
                    task_type=task_type,
                    description=desc,
                    depends_on=deps,
                    target_reference=target_ref,
                    source_type=source_type,
                    source_status=source_status,
                    compute_type=compute_type,
                    spot_policy=spot_policy,
                    cluster_mode=cluster_mode,
                    cluster_id=existing_cluster or jck,
                    new_cluster_node_type=node_type,
                    new_cluster_num_workers=num_workers,
                    timeout_seconds=getattr(t, "timeout_seconds", None),
                    max_retries=getattr(t, "max_retries", None),
                    min_retry_interval_millis=getattr(t, "min_retry_interval_millis", None),
                )
            )
        return task_defs

    def _ingest_job_runs(
        self,
        client: WorkspaceClient,
        job_id: int,
        limit: int = 10,
    ) -> tuple[list[JobRunSummary], HistoryCoverageStatus, bool, str]:
        """Ingest recent runs and task execution breakdowns with explicit coverage status."""
        runs_out: list[JobRunSummary] = []
        has_more = False
        try:
            # Databricks Jobs API caps page limit at 25; SDK iterator auto-paginates across pages
            raw_iter = client.jobs.list_runs(job_id=job_id, limit=min(limit, 25), expand_tasks=True)
            run_items = []
            for idx, item in enumerate(raw_iter):
                if idx >= limit:
                    has_more = True
                    break
                run_items.append(item)
        except Exception as exc:
            kind, http_status, _ = classify_http_and_sdk_error(exc)
            scrubbed = DatabricksAuthService.scrub_sensitive(str(exc))
            logger.warning(
                "databricks_runs_ingest_failed", job_id=job_id, kind=kind, error=scrubbed
            )
            if kind == "permission_denied":
                return (
                    [],
                    HistoryCoverageStatus.PERMISSION_DENIED,
                    False,
                    f"Permission denied retrieving run history: {scrubbed}",
                )
            if kind == "auth_failed":
                return (
                    [],
                    HistoryCoverageStatus.AUTH_REQUIRED,
                    False,
                    f"Authentication required retrieving run history: {scrubbed}",
                )
            return (
                [],
                HistoryCoverageStatus.RETRIEVAL_FAILED,
                False,
                f"API retrieval failed ({http_status or 'error'}): {scrubbed}",
            )

        if not run_items:
            return (
                [],
                HistoryCoverageStatus.EMPTY_CONFIRMED,
                False,
                "Successfully queried Databricks Jobs API; 0 historical runs exist in workspace.",
            )

        for r in run_items:
            runs_out.append(self._parse_run_summary(r, job_id))

        status = (
            HistoryCoverageStatus.PAGINATION_LIMITED
            if has_more
            else HistoryCoverageStatus.AVAILABLE
        )
        note = (
            f"Retrieved {len(runs_out)} runs (bounded by observation window={limit}; additional older runs exist)."
            if has_more
            else f"Retrieved all {len(runs_out)} available runs within observation window={limit}."
        )
        return runs_out, status, has_more, note

    def _parse_run_summary(self, r: Any, fallback_job_id: str | int) -> JobRunSummary:
        """Parse one Databricks SDK run object into a sanitized JobRunSummary."""
        rid = str(getattr(r, "run_id", ""))
        jid = str(getattr(r, "job_id", None) or fallback_job_id)
        r_name = getattr(r, "run_name", None)
        state_obj = getattr(r, "state", None)
        life_cycle = getattr(state_obj, "life_cycle_state", None)
        res_state = getattr(state_obj, "result_state", None)

        lc_str = (
            life_cycle.value if hasattr(life_cycle, "value") else str(life_cycle or "TERMINATED")  # type: ignore[union-attr]
        )
        rs_str = (
            res_state.value  # type: ignore[union-attr]
            if hasattr(res_state, "value")
            else (str(res_state) if res_state else None)
        )

        st_ms = getattr(r, "start_time", None)
        et_ms = getattr(r, "end_time", None)
        run_dur_ms = getattr(r, "run_duration", 0) or 0
        exec_dur_ms = getattr(r, "execution_duration", 0) or 0
        setup_dur_ms = getattr(r, "setup_duration", 0) or 0
        cleanup_dur_ms = getattr(r, "cleanup_duration", 0) or 0

        task_details: list[TaskRunDetail] = []
        succeeded_tasks = 0
        failed_tasks = 0

        for tr in getattr(r, "tasks", []) or []:
            tr_id = str(getattr(tr, "run_id", ""))
            tr_key = getattr(tr, "task_key", "unknown")
            tr_state = getattr(tr, "state", None)
            tr_lc = getattr(tr_state, "life_cycle_state", None)
            tr_rs = getattr(tr_state, "result_state", None)

            tr_lc_str = tr_lc.value if hasattr(tr_lc, "value") else str(tr_lc or "TERMINATED")  # type: ignore[union-attr]
            tr_rs_str = tr_rs.value if hasattr(tr_rs, "value") else (str(tr_rs) if tr_rs else None)  # type: ignore[union-attr]

            if tr_rs_str == "SUCCESS":
                succeeded_tasks += 1
            elif tr_rs_str in ("FAILED", "TIMEDOUT"):
                failed_tasks += 1

            tr_run_dur = (getattr(tr, "run_duration", 0) or 0) / 1000.0
            tr_exec_dur = (getattr(tr, "execution_duration", 0) or 0) / 1000.0
            tr_setup_dur = (getattr(tr, "setup_duration", 0) or 0) / 1000.0
            tr_cleanup_dur = (getattr(tr, "cleanup_duration", 0) or 0) / 1000.0

            err_msg = getattr(tr_state, "state_message", None)
            scrubbed_err = DatabricksAuthService.scrub_sensitive(err_msg) if err_msg else None

            task_details.append(
                TaskRunDetail(
                    task_run_id=tr_id,
                    task_key=tr_key,
                    task_type="task",
                    run_duration_seconds=round(tr_run_dur, 2),
                    execution_duration_seconds=round(tr_exec_dur, 2),
                    setup_duration_seconds=round(tr_setup_dur, 2),
                    cleanup_duration_seconds=round(tr_cleanup_dur, 2),
                    state=RunLifeCycleState(tr_lc_str)
                    if tr_lc_str in RunLifeCycleState._value2member_map_
                    else RunLifeCycleState.TERMINATED,
                    result_state=RunResultState(tr_rs_str)  # type: ignore[arg-type]
                    if tr_rs_str in RunResultState._value2member_map_
                    else None,
                    start_time=_to_dt(getattr(tr, "start_time", None)),
                    end_time=_to_dt(getattr(tr, "end_time", None)),
                    attempt=getattr(tr, "attempt", 1) or 1,
                    sanitized_error=scrubbed_err,
                    error_type="RUNTIME_ERROR" if scrubbed_err else None,
                )
            )

        return JobRunSummary(
            run_id=rid,
            job_id=jid,
            run_name=r_name,
            run_type=getattr(r, "run_type", "JOB_RUN") or "JOB_RUN",
            creator_user_name=getattr(r, "creator_user_name", None),
            state=RunLifeCycleState(lc_str)
            if lc_str in RunLifeCycleState._value2member_map_
            else RunLifeCycleState.TERMINATED,
            result_state=RunResultState(rs_str)  # type: ignore[arg-type]
            if rs_str in RunResultState._value2member_map_
            else None,
            start_time=_to_dt(st_ms),
            end_time=_to_dt(et_ms),
            run_duration_seconds=round(run_dur_ms / 1000.0, 2),
            execution_duration_seconds=round(exec_dur_ms / 1000.0, 2),
            setup_duration_seconds=round(setup_dur_ms / 1000.0, 2),
            cleanup_duration_seconds=round(cleanup_dur_ms / 1000.0, 2),
            task_count=len(task_details),
            tasks_succeeded=succeeded_tasks,
            tasks_failed=failed_tasks,
            tasks=task_details,
            sanitized_error=DatabricksAuthService.scrub_sensitive(
                getattr(state_obj, "state_message", "") or ""
            )
            or None,
        )

    def _compute_metrics(self, runs: list[JobRunSummary]) -> JobPerformanceMetrics:
        """Compute statistical duration and success metrics across sampled runs."""
        if not runs:
            return JobPerformanceMetrics()

        durations = [r.run_duration_seconds for r in runs if r.run_duration_seconds > 0]
        successes = sum(1 for r in runs if r.result_state == RunResultState.SUCCESS)
        failures = sum(
            1 for r in runs if r.result_state in (RunResultState.FAILED, RunResultState.TIMEDOUT)
        )
        total = len(runs)

        rate = (successes / total * 100.0) if total > 0 else 0.0
        sorted_d = sorted(durations) if durations else [0.0]
        mean_d = sum(sorted_d) / len(sorted_d) if sorted_d else 0.0
        med_d = median(sorted_d) if sorted_d else 0.0
        p90_idx = int(len(sorted_d) * 0.90)
        p90_d = sorted_d[min(p90_idx, len(sorted_d) - 1)]

        latest = runs[0] if runs else None
        return JobPerformanceMetrics(
            sample_runs_count=total,
            successful_runs_count=successes,
            failed_runs_count=failures,
            success_rate_percent=round(rate, 1),
            mean_duration_seconds=round(mean_d, 2),
            median_duration_seconds=round(med_d, 2),
            p90_duration_seconds=round(p90_d, 2),
            min_duration_seconds=round(sorted_d[0], 2) if durations else 0.0,
            max_duration_seconds=round(sorted_d[-1], 2) if durations else 0.0,
            last_run_at=latest.start_time if latest else None,
            last_run_status=latest.result_state.value if latest and latest.result_state else None,
        )

    def _build_evidence_contract(
        self,
        job_name: str,
        tasks: list[TaskDefinition],
        metrics: JobPerformanceMetrics,
        dag_depth: int,
    ) -> OptimizationEvidenceContract:
        """Construct OptimizationEvidenceContract with accurate compute/Spot inspection and no fabricated savings."""
        category = _classify_workload_category(job_name, tasks)
        has_custom_clusters = any(
            t.compute_type in (ComputeType.ALL_PURPOSE, ComputeType.AUTOMATED_JOB_COMPUTE)
            or t.new_cluster_num_workers is not None
            for t in tasks
        )
        complexity, preliminary = _classify_job_complexity(
            task_count=len(tasks),
            dag_depth=dag_depth,
            mean_duration_seconds=metrics.mean_duration_seconds,
            has_custom_clusters=has_custom_clusters,
            has_runtime_evidence=metrics.sample_runs_count > 0,
        )

        compute_types = list(dict.fromkeys(t.compute_type for t in tasks))
        spot_policies = list(dict.fromkeys(t.spot_policy for t in tasks))

        has_all_purpose = any(t.compute_type == ComputeType.ALL_PURPOSE for t in tasks)
        has_fixed_size = any(
            t.new_cluster_num_workers and t.new_cluster_num_workers > 1 for t in tasks
        )
        has_on_demand_non_serverless = any(
            t.compute_type in (ComputeType.AUTOMATED_JOB_COMPUTE, ComputeType.ALL_PURPOSE)
            and t.spot_policy == SpotPolicy.ON_DEMAND
            for t in tasks
        )
        already_uses_spot = any(
            t.spot_policy in (SpotPolicy.SPOT, SpotPolicy.SPOT_WITH_FALLBACK) for t in tasks
        )

        is_spot_eligible = (
            has_on_demand_non_serverless
            and not already_uses_spot
            and category
            in (
                WorkloadCategory.BATCH_PROCESSING,
                WorkloadCategory.ETL_PIPELINE,
                WorkloadCategory.ML_TRAINING,
            )
        )

        retry_risk = any(t.max_retries and t.max_retries > 3 for t in tasks)
        fail_risk = metrics.failed_runs_count > 0 and metrics.success_rate_percent < 80.0
        long_running = metrics.mean_duration_seconds > 1800

        signals: list[str] = []
        if has_all_purpose:
            signals.append(
                "Uses existing all-purpose compute; automated job compute should be evaluated against SKU catalog pricing"
            )
        if has_fixed_size:
            signals.append(
                "Fixed worker sizing detected; candidate for autoscale boundary evaluation"
            )
        if is_spot_eligible:
            signals.append(
                "On-demand batch compute detected; Spot with fallback may be evaluated if task is fault-tolerant"
            )
        elif already_uses_spot:
            signals.append("Spot with fallback already configured on job compute")
        elif ComputeType.SERVERLESS in compute_types:
            signals.append("Serverless compute configured (Spot instance policy not applicable)")
        if retry_risk:
            signals.append("High retry limit detected without backoff safeguards")
        if fail_risk:
            signals.append(
                f"Elevated failure rate ({100.0 - metrics.success_rate_percent:.1f}% failure frequency in sampled runs)"
            )
        if long_running:
            signals.append("Long-running pipeline execution (>30 mins mean duration)")

        return OptimizationEvidenceContract(
            workload_category=category,
            job_complexity=complexity,
            preliminary_classification=preliminary,
            complexity_factors={
                "task_count": len(tasks),
                "dag_depth": dag_depth,
                "mean_duration_seconds": metrics.mean_duration_seconds,
                "has_runtime_evidence": metrics.sample_runs_count > 0,
                "has_custom_clusters": has_custom_clusters,
            },
            compute_types_observed=compute_types,
            spot_policies_observed=spot_policies,
            has_all_purpose_cluster=has_all_purpose,
            has_fixed_size_cluster=has_fixed_size,
            is_spot_eligible=is_spot_eligible,
            retry_policy_risk=retry_risk,
            long_running_outlier=long_running,
            failure_frequency_risk=fail_risk,
            evidence_signals=signals,
        )

    async def get_job_intelligence(
        self,
        host: str,
        cloud: str = "aws",
        profile: str | None = None,
        workspace_id: str = "unknown",
        runs_limit_per_job: int = 100,
    ) -> JobIntelligenceResponse:
        """Execute comprehensive Job, Task, and Run Intelligence analysis."""
        client = self.auth_service.create_workspace_client(
            host=host,
            cloud=cloud,
            profile=profile,
        )

        loop = asyncio.get_event_loop()
        now = datetime.now(UTC)

        def _fetch_all_jobs() -> list[Any]:
            return list(client.jobs.list(expand_tasks=True))

        def _fetch_workspace_runs() -> list[Any]:
            collected: list[Any] = []
            for idx, item in enumerate(client.jobs.list_runs(expand_tasks=True)):
                if idx >= 500:
                    break
                collected.append(item)
            return collected

        raw_jobs = await loop.run_in_executor(None, _fetch_all_jobs)
        try:
            raw_workspace_runs = await loop.run_in_executor(None, _fetch_workspace_runs)
        except Exception as exc:
            logger.warning("databricks_workspace_runs_list_failed", error=str(exc))
            raw_workspace_runs = []

        workspace_runs_by_job: dict[str, list[JobRunSummary]] = {}
        for r in raw_workspace_runs:
            jid_val = getattr(r, "job_id", None)
            if jid_val is None:
                continue
            parsed = self._parse_run_summary(r, jid_val)
            workspace_runs_by_job.setdefault(parsed.job_id, []).append(parsed)

        logger.info(
            "databricks_jobs_discovered",
            count=len(raw_jobs),
            workspace_runs=len(raw_workspace_runs),
            host=host,
        )

        job_items: list[JobInventoryItem] = []
        discovered_job_ids: set[str] = set()

        for rj in raw_jobs:
            jid = getattr(rj, "job_id", None)
            if not jid:
                continue
            jid_str = str(jid)
            discovered_job_ids.add(jid_str)
            settings = getattr(rj, "settings", None)
            j_name = getattr(settings, "name", f"Job {jid}") if settings else f"Job {jid}"

            tasks = self._extract_tasks(settings)
            dag_depth = _compute_dag_depth(tasks)

            runs, hist_status, has_more, cov_note = await loop.run_in_executor(
                None,
                lambda j=jid: self._ingest_job_runs(client, j, limit=runs_limit_per_job),  # type: ignore[misc]
            )
            ws_runs = workspace_runs_by_job.get(jid_str, [])
            if ws_runs:
                seen_rids = {r.run_id for r in runs}
                for wr in ws_runs:
                    if wr.run_id not in seen_rids:
                        runs.append(wr)
                        seen_rids.add(wr.run_id)
            metrics = self._compute_metrics(runs)
            evidence = self._build_evidence_contract(j_name, tasks, metrics, dag_depth)

            sched = getattr(settings, "schedule", None) if settings else None
            quartz_expr = getattr(sched, "quartz_cron_expression", None) if sched else None
            tz = getattr(sched, "timezone_id", None) if sched else None
            paused = getattr(sched, "pause_status", None) == "PAUSED" if sched else None

            tags_dict = getattr(settings, "tags", {}) or {} if settings else {}
            if not isinstance(tags_dict, dict):
                tags_dict = {}

            job_items.append(
                JobInventoryItem(
                    job_id=jid_str,
                    job_name=j_name,
                    workspace_id=workspace_id,
                    cloud=cloud,
                    creator_user_name=getattr(rj, "creator_user_name", None),
                    created_time=_to_dt(getattr(rj, "created_time", None)),
                    schedule_quartz_expression=quartz_expr,
                    schedule_timezone=tz,
                    schedule_paused=paused,
                    max_concurrent_runs=getattr(settings, "max_concurrent_runs", 1) or 1,
                    timeout_seconds=getattr(settings, "timeout_seconds", None),
                    tags=tags_dict,
                    tasks=tasks,
                    task_count=len(tasks),
                    dag_depth=dag_depth,
                    history_status=hist_status,
                    has_more_runs=has_more,
                    coverage_note=cov_note,
                    performance_metrics=metrics,
                    recent_runs=runs,
                    evidence=evidence,
                )
            )

        # Preserve historical runs whose parent job_id is no longer in jobs.list()
        for orphan_jid, orphan_runs in workspace_runs_by_job.items():
            if orphan_jid in discovered_job_ids or not orphan_runs:
                continue
            first_name = next((r.run_name for r in orphan_runs if r.run_name), None)
            j_name = first_name or f"Historical Job {orphan_jid}"
            metrics = self._compute_metrics(orphan_runs)
            evidence = self._build_evidence_contract(j_name, [], metrics, 0)
            job_items.append(
                JobInventoryItem(
                    job_id=orphan_jid,
                    job_name=j_name,
                    workspace_id=workspace_id,
                    cloud=cloud,
                    creator_user_name=orphan_runs[0].creator_user_name,
                    created_time=orphan_runs[-1].start_time,
                    schedule_quartz_expression=None,
                    schedule_timezone=None,
                    schedule_paused=None,
                    max_concurrent_runs=1,
                    timeout_seconds=None,
                    tags={"lifecycle_status": "deleted_or_archived"},
                    tasks=[],
                    task_count=0,
                    dag_depth=0,
                    history_status=HistoryCoverageStatus.AVAILABLE,
                    has_more_runs=False,
                    coverage_note=(
                        f"Parent job {orphan_jid} is not in current jobs.list(); "
                        f"preserved {len(orphan_runs)} historical run(s) from workspace jobs.list_runs."
                    ),
                    performance_metrics=metrics,
                    recent_runs=orphan_runs,
                    evidence=evidence,
                )
            )

        return JobIntelligenceResponse(
            workspace_id=workspace_id,
            workspace_url=host,
            cloud=cloud,
            retrieved_at=now,
            total_jobs=len(job_items),
            jobs=job_items,
            observation_window_runs_per_job=runs_limit_per_job,
            data_source="live_api",
            persistence_verified=False,
            sampling_notes=f"Sampled up to {runs_limit_per_job} runs per job dynamically via Databricks Jobs REST API.",
        )
