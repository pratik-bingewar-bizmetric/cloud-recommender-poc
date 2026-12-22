"""Schemas for Phase D9.6.2D AWS Compute, Storage, Lambda & Unified Governance Intelligence."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

RuntimeLifecycleStatus = Literal["SUPPORTED", "DEPRECATED", "EOL_APPROACHING", "UNKNOWN"]


class AwsHistoricalResourceSignal(BaseModel):
    service: str
    region: str
    resource_id: str
    lifecycle_classification: Literal[
        "CURRENT_RESOURCE",
        "PREVIOUSLY_OBSERVED",
        "HISTORICAL_METRIC_ONLY",
        "TERMINATED_VERIFIED",
        "HISTORICAL_LOG_GROUP_NO_CURRENT_FN",
    ]
    descriptor_count: int = 0
    note: str


class AwsEc2EbsSummary(BaseModel):
    scanned_regions: list[str]
    current_instances_count: int = 0
    current_volumes_count: int = 0
    current_snapshots_count: int = 0
    ec2_metric_descriptors_by_region: dict[str, int] = Field(default_factory=dict)
    ebs_metric_descriptors_by_region: dict[str, int] = Field(default_factory=dict)
    cwagent_descriptors_by_region: dict[str, int] = Field(default_factory=dict)
    historical_metric_only_resources: list[AwsHistoricalResourceSignal] = Field(
        default_factory=list
    )
    telemetry_note: str = (
        "Unavailable CPU, memory, disk, or network metrics are never reported as zero; "
        "historical metric descriptors do not prove current active instances."
    )


class AwsLambdaFunctionItem(BaseModel):
    function_name: str
    function_arn: str | None = None
    region: str
    runtime: str | None = None
    memory_mb: int | None = None
    timeout_seconds: int | None = None
    architectures: list[str] = Field(default_factory=list)
    last_modified: str | None = None
    role_arn: str | None = None
    role_name: str | None = None
    role_status: str = "ROLE_NOT_YET_VERIFIED"
    logging_config: dict[str, Any] = Field(default_factory=dict)
    cfn_stack_name: str | None = None
    runtime_lifecycle_status: RuntimeLifecycleStatus = "UNKNOWN"
    runtime_lifecycle_note: str | None = None
    metric_availability: Literal["LIVE", "NO_DESCRIPTORS", "UNAVAILABLE"] = "NO_DESCRIPTORS"


class AwsHistoricalLambdaLogGroup(BaseModel):
    log_group_name: str
    region: str
    retention_days: int | None = None
    has_current_function: bool = False
    classification: Literal["MATCHED_CURRENT_FUNCTION", "HISTORICAL_OR_POSSIBLE_ORPHAN"] = (
        "HISTORICAL_OR_POSSIBLE_ORPHAN"
    )


class AwsS3BucketItem(BaseModel):
    bucket_name: str
    region: str | None = None
    creation_date: datetime | None = None
    versioning_status: str | None = None
    encryption_algorithm: str | None = None
    public_access_block: dict[str, Any] = Field(default_factory=dict)
    ownership_controls: str | None = None
    has_public_acl: bool | None = None
    policy_status_public: bool | None = None
    exposure_classification: Literal[
        "PROTECTED",
        "PUBLIC_ACCESS_BLOCK_DISABLED_PRIVATE_ACL",
        "CONFIRMED_PUBLIC_EXPOSURE",
        "NOT_INSPECTED",
    ] = "NOT_INSPECTED"
    lifecycle_rules_count: int | None = None
    storage_bytes: float | None = None
    object_count: float | None = None
    cost_attribution_note: str = (
        "Bucket-level cost attribution requires approved Cost Explorer / CUR mapping."
    )


class AwsCloudFormationStackItem(BaseModel):
    stack_name: str
    region: str
    stack_status: str
    drift_status: str = "NOT_CHECKED"
    failed_resource_logical_id: str | None = None
    failed_resource_physical_id: str | None = None
    failure_reason: str | None = None


class AwsUnifiedGovernanceFinding(BaseModel):
    finding_id: str
    category_type: Literal[
        "technical_risk", "security_risk", "cost_opportunity", "operational_info"
    ]
    severity: Literal["high", "medium", "low", "info"]
    service: str
    resource_id: str
    scope: str
    evidence: str
    recommendation: str
    remediation_prerequisites: str
    timestamp: datetime
    advisory_only: bool = True


class AwsComputeStorageLambdaResponse(BaseModel):
    account_id: str
    connection_id: str
    scanned_regions: list[str]
    data_source: Literal["live_aws_sdk", "persisted_cache"]
    ec2_ebs: AwsEc2EbsSummary
    lambda_functions: list[AwsLambdaFunctionItem] = Field(default_factory=list)
    lambda_metric_descriptors_by_region: dict[str, int] = Field(default_factory=dict)
    historical_lambda_log_groups: list[AwsHistoricalLambdaLogGroup] = Field(default_factory=list)
    s3_buckets: list[AwsS3BucketItem] = Field(default_factory=list)
    cloudformation_stacks: list[AwsCloudFormationStackItem] = Field(default_factory=list)
    unified_governance_findings: list[AwsUnifiedGovernanceFinding] = Field(default_factory=list)
    access_restrictions: list[str] = Field(default_factory=list)
    last_synced_at: datetime | None = None
