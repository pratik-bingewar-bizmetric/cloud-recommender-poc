"""Schemas for Phase D9.6.2B AWS Database & Redshift Serverless Intelligence."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

DatabaseDiscoveryStatus = Literal[
    "DISCOVERED",
    "NO_RESOURCES_IN_VERIFIED_SCOPE",
    "ACCESS_RESTRICTED",
    "UNSUPPORTED_REGION",
    "API_ERROR",
    "NOT_YET_VERIFIED",
]


class AwsDatabaseServiceRegionStatus(BaseModel):
    service: str
    region: str
    status: DatabaseDiscoveryStatus
    resource_count: int = 0
    detail: str | None = None


class AwsDatabaseResourceItem(BaseModel):
    service: str
    resource_type: str
    resource_id: str
    resource_name: str
    resource_arn: str | None = None
    parent_resource_id: str | None = None
    region: str
    status: str
    tags: list[dict[str, str]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AwsRedshiftUsageLimitItem(BaseModel):
    usage_limit_id: str
    resource_arn: str | None = None
    usage_type: str | None = None
    amount_rpu_hours: int | None = None
    period: str | None = None
    breach_action: str | None = None


class AwsDatabaseRecoveryPointItem(BaseModel):
    service: str = "redshift-serverless"
    region: str
    namespace_name: str | None = None
    item_type: Literal["recovery_point", "snapshot"]
    item_id: str
    status: str | None = None
    created_time: datetime | None = None
    total_size_mb: float | None = None


class AwsRedshiftMetricDescriptor(BaseModel):
    namespace: str = "AWS/Redshift-Serverless"
    metric_name: str
    dimensions: dict[str, str] = Field(default_factory=dict)
    dimension_scope: Literal["workgroup", "namespace", "database"]


class AwsRedshiftMetricPoint(BaseModel):
    timestamp: datetime
    value: float | None = None
    rpu_hours_equivalent: float | None = None
    unit: str | None = None
    statistic: str


class AwsRedshiftMetricSeries(BaseModel):
    resource_id: str
    region: str
    namespace: str = "AWS/Redshift-Serverless"
    metric_name: str
    dimensions: dict[str, str] = Field(default_factory=dict)
    dimension_scope: Literal["workgroup", "namespace", "database"]
    statistic: str
    raw_unit: str | None = None
    semantic_note: str | None = None
    collection_status: Literal["LIVE", "NO_DATAPOINTS", "APPROVAL_REQUIRED", "UNAVAILABLE"] = "LIVE"
    datapoints: list[AwsRedshiftMetricPoint] = Field(default_factory=list)


class AwsRedshiftServerlessWorkgroupItem(BaseModel):
    workgroup_id: str
    workgroup_name: str
    workgroup_arn: str | None = None
    namespace_name: str | None = None
    region: str
    status: str
    base_capacity_rpu: int | None = None
    max_capacity_rpu: int | None = None
    publicly_accessible: bool | None = None
    enhanced_vpc_routing: bool | None = None
    require_ssl: bool | None = None
    enable_user_activity_logging: bool | None = None
    tags: list[dict[str, str]] = Field(default_factory=list)
    status_note: str = (
        "AVAILABLE indicates workgroup configuration readiness, not continuous compute execution."
    )


class AwsRedshiftServerlessNamespaceItem(BaseModel):
    namespace_id: str
    namespace_name: str
    namespace_arn: str | None = None
    region: str
    status: str
    db_name: str | None = None
    kms_key_id: str | None = None
    log_exports: list[str] = Field(default_factory=list)
    tags: list[dict[str, str]] = Field(default_factory=list)


class AwsDatabaseCostSummary(BaseModel):
    account_id: str
    currency: str = "USD"
    actual_billed_spend_usd: float | None = None
    catalog_estimate_usd: float | None = None
    compute_usage_usd: float | None = None
    storage_usd: float | None = None
    snapshot_backup_usd: float | None = None
    unallocated_usd: float | None = None
    billed_attribution_available: bool = False
    cost_source: str = "persisted_cost_explorer_snapshot"
    attribution_notes: list[str] = Field(default_factory=list)


class AwsDatabaseGovernanceFinding(BaseModel):
    finding_id: str
    service: str
    resource_id: str
    region: str
    category: str
    severity: Literal["high", "medium", "low", "info"]
    title: str
    evidence: str
    advisory_guidance: str
    advisory_only: bool = True


class AwsDatabaseIntelligenceResponse(BaseModel):
    account_id: str
    connection_id: str
    scanned_regions: list[str]
    data_source: Literal["live_aws_sdk", "persisted_cache", "partial_cache"]
    service_region_matrix: list[AwsDatabaseServiceRegionStatus] = Field(default_factory=list)
    other_database_resources: list[AwsDatabaseResourceItem] = Field(default_factory=list)
    redshift_workgroups: list[AwsRedshiftServerlessWorkgroupItem] = Field(default_factory=list)
    redshift_namespaces: list[AwsRedshiftServerlessNamespaceItem] = Field(default_factory=list)
    redshift_usage_limits: list[AwsRedshiftUsageLimitItem] = Field(default_factory=list)
    recovery_points: list[AwsDatabaseRecoveryPointItem] = Field(default_factory=list)
    snapshots: list[AwsDatabaseRecoveryPointItem] = Field(default_factory=list)
    metric_descriptors: list[AwsRedshiftMetricDescriptor] = Field(default_factory=list)
    metric_series: list[AwsRedshiftMetricSeries] = Field(default_factory=list)
    charged_seconds_descriptor_present: bool = False
    cost_summary: AwsDatabaseCostSummary
    governance_findings: list[AwsDatabaseGovernanceFinding] = Field(default_factory=list)
    access_restrictions: list[str] = Field(default_factory=list)
    last_synced_at: datetime | None = None

