"""Pydantic domain schemas for Databricks Job, Task, and Execution Intelligence (Phase D3)."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class WorkloadCategory(StrEnum):
    """Primary operational workload category."""

    BATCH_PROCESSING = "batch_processing"
    ETL_PIPELINE = "etl_pipeline"
    ML_TRAINING = "ml_training"
    ML_INFERENCE = "ml_inference"
    STREAMING = "streaming"
    OTHER_OR_UNKNOWN = "other_or_unknown"


class JobComplexity(StrEnum):
    """Job complexity level based on task DAG depth, duration, and dependencies."""

    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class HistoryCoverageStatus(StrEnum):
    """Explicit historical execution retrieval status."""

    AVAILABLE = "AVAILABLE"
    EMPTY_CONFIRMED = "EMPTY_CONFIRMED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    RETRIEVAL_FAILED = "RETRIEVAL_FAILED"
    OBSERVATION_WINDOW_LIMITED = "OBSERVATION_WINDOW_LIMITED"
    PAGINATION_LIMITED = "PAGINATION_LIMITED"
    HISTORY_UNAVAILABLE = "HISTORY_UNAVAILABLE"


class ComputeType(StrEnum):
    """Databricks compute classification for a task."""

    SERVERLESS = "SERVERLESS"
    ALL_PURPOSE = "ALL_PURPOSE"
    AUTOMATED_JOB_COMPUTE = "AUTOMATED_JOB_COMPUTE"
    UNKNOWN = "UNKNOWN"


class SpotPolicy(StrEnum):
    """AWS/Cloud instance spot availability policy."""

    SPOT = "SPOT"
    SPOT_WITH_FALLBACK = "SPOT_WITH_FALLBACK"
    ON_DEMAND = "ON_DEMAND"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    UNKNOWN = "UNKNOWN"


class SourceAccessStatus(StrEnum):
    """Source code accessibility state."""

    SOURCE_ACCESSIBLE = "SOURCE_ACCESSIBLE"
    SOURCE_RESTRICTED = "SOURCE_RESTRICTED"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"


class RunLifeCycleState(StrEnum):
    """Databricks Run lifecycle state."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    TERMINATING = "TERMINATING"
    TERMINATED = "TERMINATED"
    SKIPPED = "SKIPPED"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    BLOCKED = "BLOCKED"
    WAITING_FOR_RETRY = "WAITING_FOR_RETRY"


class RunResultState(StrEnum):
    """Databricks Run result state."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    TIMEDOUT = "TIMEDOUT"
    CANCELED = "CANCELED"
    MAXIMUM_CONCURRENT_RUNS_REACHED = "MAXIMUM_CONCURRENT_RUNS_REACHED"
    EXCLUDED = "EXCLUDED"


class TaskDefinition(BaseModel):
    """Definition of a task within a job DAG."""

    task_key: str
    task_type: str = Field(description="e.g. notebook_task, spark_python_task, sql_task, etc.")
    description: str | None = None
    depends_on: list[str] = Field(default_factory=list, description="List of parent task_keys")
    target_reference: str | None = Field(
        default=None, description="Notebook path, script path, or query ID"
    )
    source_type: str | None = Field(default=None, description="WORKSPACE, GIT, or S3/DBFS")
    source_status: SourceAccessStatus = SourceAccessStatus.SOURCE_UNAVAILABLE
    compute_type: ComputeType = ComputeType.UNKNOWN
    spot_policy: SpotPolicy = SpotPolicy.UNKNOWN
    cluster_mode: str | None = Field(
        default=None, description="existing_cluster, job_cluster, serverless, or unknown"
    )
    cluster_id: str | None = None
    new_cluster_node_type: str | None = None
    new_cluster_num_workers: int | None = None
    timeout_seconds: int | None = None
    max_retries: int | None = None
    min_retry_interval_millis: int | None = None


class TaskRunDetail(BaseModel):
    """Execution telemetry for a single task run."""

    task_run_id: str
    task_key: str
    task_type: str
    run_duration_seconds: float = 0.0
    execution_duration_seconds: float = 0.0
    setup_duration_seconds: float = 0.0
    cleanup_duration_seconds: float = 0.0
    state: RunLifeCycleState
    result_state: RunResultState | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    attempt: int = 1
    cluster_instance_id: str | None = None
    sanitized_error: str | None = Field(
        default=None, description="Sanitized, secret-scrubbed error or failure reason"
    )
    error_type: str | None = None


class JobRunSummary(BaseModel):
    """Summary of a parent job execution run."""

    run_id: str
    job_id: str
    run_name: str | None = None
    run_type: str = "JOB_RUN"
    creator_user_name: str | None = None
    state: RunLifeCycleState
    result_state: RunResultState | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    run_duration_seconds: float = 0.0
    execution_duration_seconds: float = 0.0
    setup_duration_seconds: float = 0.0
    cleanup_duration_seconds: float = 0.0
    task_count: int = 0
    tasks_succeeded: int = 0
    tasks_failed: int = 0
    tasks: list[TaskRunDetail] = Field(default_factory=list)
    sanitized_error: str | None = None


class JobPerformanceMetrics(BaseModel):
    """Historical performance metrics derived from sampled runs."""

    sample_runs_count: int = 0
    successful_runs_count: int = 0
    failed_runs_count: int = 0
    success_rate_percent: float = 0.0
    mean_duration_seconds: float = 0.0
    median_duration_seconds: float = 0.0
    p90_duration_seconds: float = 0.0
    min_duration_seconds: float = 0.0
    max_duration_seconds: float = 0.0
    last_run_at: datetime | None = None
    last_run_status: str | None = None


class OptimizationEvidenceContract(BaseModel):
    """Structured evidence prepared for downstream D4-D7 optimization engines."""

    workload_category: WorkloadCategory = WorkloadCategory.OTHER_OR_UNKNOWN
    job_complexity: JobComplexity = JobComplexity.INSUFFICIENT_EVIDENCE
    preliminary_classification: bool = True
    complexity_factors: dict[str, Any] = Field(default_factory=dict)
    compute_types_observed: list[ComputeType] = Field(default_factory=list)
    spot_policies_observed: list[SpotPolicy] = Field(default_factory=list)
    has_all_purpose_cluster: bool = False
    has_fixed_size_cluster: bool = False
    is_spot_eligible: bool = False
    retry_policy_risk: bool = False
    long_running_outlier: bool = False
    failure_frequency_risk: bool = False
    evidence_signals: list[str] = Field(default_factory=list)


class JobInventoryItem(BaseModel):
    """Complete Job and Task Intelligence representation of a Databricks Job."""

    job_id: str
    job_name: str
    workspace_id: str
    cloud: str = "aws"
    creator_user_name: str | None = None
    created_time: datetime | None = None
    schedule_quartz_expression: str | None = None
    schedule_timezone: str | None = None
    schedule_paused: bool | None = None
    max_concurrent_runs: int = 1
    timeout_seconds: int | None = None
    tags: dict[str, str] = Field(default_factory=dict)
    tasks: list[TaskDefinition] = Field(default_factory=list)
    task_count: int = 0
    dag_depth: int = 1
    history_status: HistoryCoverageStatus = HistoryCoverageStatus.HISTORY_UNAVAILABLE
    has_more_runs: bool = False
    coverage_note: str | None = None
    performance_metrics: JobPerformanceMetrics = Field(default_factory=JobPerformanceMetrics)
    recent_runs: list[JobRunSummary] = Field(default_factory=list)
    evidence: OptimizationEvidenceContract = Field(default_factory=OptimizationEvidenceContract)


class JobIntelligenceResponse(BaseModel):
    """API response contract for Databricks Job Intelligence."""

    workspace_id: str
    workspace_url: str
    cloud: str = "aws"
    retrieved_at: datetime
    total_jobs: int = 0
    jobs: list[JobInventoryItem] = Field(default_factory=list)
    observation_window_runs_per_job: int = 10
    data_source: str = "live_api"
    persistence_verified: bool = False
    sampling_notes: str = ""
