"""Schemas for Phase D9.6.2C AWS Glue Workload Intelligence, Governance & Optimization."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

GlueRoleStatus = Literal[
    "ROLE_AVAILABLE",
    "ROLE_NOT_FOUND",
    "ROLE_ACCESS_RESTRICTED",
    "ROLE_NOT_YET_VERIFIED",
]


class AwsGlueJobRunItem(BaseModel):
    run_id: str
    job_name: str
    region: str
    job_run_state: str
    started_on: datetime | None = None
    completed_on: datetime | None = None
    execution_time_seconds: int | None = None
    worker_type: str | None = None
    number_of_workers: int | None = None
    dpu_seconds: float | None = None
    attempt: int | None = None
    error_message_redacted: str | None = None


class AwsGlueJobItem(BaseModel):
    job_name: str
    region: str
    command_name: str
    job_category: Literal["spark_etl", "python_shell", "streaming", "other"]
    glue_version: str | None = None
    worker_type: str | None = None
    number_of_workers: int | None = None
    max_capacity: float | None = None
    role_arn: str | None = None
    role_name: str | None = None
    role_status: GlueRoleStatus = "ROLE_NOT_YET_VERIFIED"
    safe_arguments: dict[str, str] = Field(default_factory=dict)
    sensitive_argument_keys: list[str] = Field(default_factory=list)
    tags: dict[str, str] = Field(default_factory=dict)
    recent_runs: list[AwsGlueJobRunItem] = Field(default_factory=list)
    run_history_status: Literal["AVAILABLE", "EMPTY_RETAINED_HISTORY", "ACCESS_RESTRICTED"] = (
        "EMPTY_RETAINED_HISTORY"
    )
    run_history_note: str = "Empty retained run history does not prove the job has never executed; AWS Glue retains job runs for a limited window."
    monitoring_capabilities: list[str] = Field(default_factory=list)
    spark_ui_applicable: bool = False
    is_continuously_active: bool = False


class AwsGlueWorkflowNode(BaseModel):
    node_type: str
    name: str
    region: str
    reference_status: Literal[
        "RESOLVED", "MISSING_JOB_REFERENCE", "INACCESSIBLE", "NOT_APPLICABLE"
    ] = "NOT_APPLICABLE"


class AwsGlueWorkflowEdge(BaseModel):
    source_id: str
    destination_id: str


class AwsGlueWorkflowItem(BaseModel):
    workflow_name: str
    region: str
    nodes: list[AwsGlueWorkflowNode] = Field(default_factory=list)
    edges: list[AwsGlueWorkflowEdge] = Field(default_factory=list)
    broken_dependencies: list[dict[str, str]] = Field(default_factory=list)
    last_run_status: str | None = None


class AwsGlueTriggerItem(BaseModel):
    trigger_name: str
    region: str
    trigger_type: str
    state: str
    workflow_name: str | None = None
    referenced_jobs: list[str] = Field(default_factory=list)


class AwsGlueGovernanceFinding(BaseModel):
    finding_id: str
    resource_id: str
    resource_type: Literal["glue_job", "glue_workflow", "glue_trigger", "iam_role"]
    region: str
    category: str
    severity: Literal["high", "medium", "low", "info"]
    title: str
    evidence: str
    impact: str
    advisory_guidance: str
    advisory_only: bool = True


class AwsGlueOptimizationRecommendation(BaseModel):
    recommendation_id: str
    job_name: str
    region: str
    job_category: str
    title: str
    category: str
    evidence: str
    advisory_guidance: str
    estimated_savings_usd: float | None = None
    savings_note: str = "Savings not fabricated; requires observed execution duration and Cost Explorer attribution."


class AwsGlueCostSummary(BaseModel):
    account_id: str
    currency: str = "USD"
    actual_billed_spend_usd: float | None = None
    dpu_usage_estimate_usd: float | None = None
    billed_attribution_available: bool = False
    attribution_notes: list[str] = Field(default_factory=list)


class AwsGlueNormalizedWorkload(BaseModel):
    workload_id: str
    workload_name: str
    provider: str = "aws_glue"
    region: str
    workload_type: str
    runtime_version: str | None = None
    worker_summary: str
    role_status: GlueRoleStatus
    governance_risk_count: int = 0
    optimization_count: int = 0
    is_continuously_active: bool = False
    owner_resolved: bool = False
    owner_note: str = "Creator/tag metadata is not treated as verified approval authority."


class AwsGlueIntelligenceResponse(BaseModel):
    account_id: str
    connection_id: str
    scanned_regions: list[str]
    data_source: Literal["live_aws_sdk", "persisted_cache"]
    jobs: list[AwsGlueJobItem] = Field(default_factory=list)
    workflows: list[AwsGlueWorkflowItem] = Field(default_factory=list)
    triggers: list[AwsGlueTriggerItem] = Field(default_factory=list)
    crawlers_count: int = 0
    sessions_count: int = 0
    catalog_databases_count: int = 0
    governance_findings: list[AwsGlueGovernanceFinding] = Field(default_factory=list)
    optimization_recommendations: list[AwsGlueOptimizationRecommendation] = Field(
        default_factory=list
    )
    normalized_workloads: list[AwsGlueNormalizedWorkload] = Field(default_factory=list)
    cost_summary: AwsGlueCostSummary
    access_restrictions: list[str] = Field(default_factory=list)
    last_synced_at: datetime | None = None
