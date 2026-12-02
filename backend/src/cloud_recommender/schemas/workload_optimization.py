"""Unified Multi-Cloud Workload Optimization & Permission Intelligence schemas (Phase D9)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class WorkloadProvider(StrEnum):
    AZURE_DATABRICKS = "azure_databricks"
    AWS_DATABRICKS = "aws_databricks"
    GCP_DATABRICKS = "gcp_databricks"
    AZURE = "azure"
    AWS = "aws"
    GCP = "gcp"


class CapabilitySupportLevel(StrEnum):
    SUPPORTED_LIVE_VERIFIED = "Supported and live verified"
    IMPLEMENTED_AUTOMATED_VERIFIED = "Implemented and automated verified"
    PARTIALLY_SUPPORTED = "Partially supported"
    ACCESS_RESTRICTED = "Access restricted"
    UNSUPPORTED_BY_PROVIDER = "Unsupported by provider"
    BLOCKED_BY_EXTERNAL_DEPENDENCY = "Blocked by external dependency"
    NOT_YET_VERIFIED = "Not yet verified"


class PermissionAvailabilityStatus(StrEnum):
    ACCESS_GRANTED = "ACCESS_GRANTED"
    ACCESS_DENIED = "ACCESS_DENIED"
    AUTHENTICATION_REQUIRED = "AUTHENTICATION_REQUIRED"
    SOURCE_NOT_FOUND = "SOURCE_NOT_FOUND"
    SOURCE_TYPE_UNSUPPORTED = "SOURCE_TYPE_UNSUPPORTED"
    API_DISABLED = "API_DISABLED"
    DATA_UNAVAILABLE = "DATA_UNAVAILABLE"
    OWNER_UNKNOWN = "OWNER_UNKNOWN"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    NOT_YET_VERIFIED = "NOT_YET_VERIFIED"


class CapabilityMatrixEntry(BaseModel):
    provider: str
    workload_type: str
    display_name: str
    workload_discovery: CapabilitySupportLevel
    configuration_discovery: CapabilitySupportLevel
    owner_discovery: CapabilitySupportLevel
    execution_history: CapabilitySupportLevel
    task_dependencies: CapabilitySupportLevel
    source_code: CapabilitySupportLevel
    compute_metrics: CapabilitySupportLevel
    cost_attribution: CapabilitySupportLevel
    permission_inspection: CapabilitySupportLevel
    deterministic_optimization: CapabilitySupportLevel
    ai_assisted_optimization: CapabilitySupportLevel
    access_request_management: CapabilitySupportLevel
    notes: str | None = None


class CapabilityMatrixResponse(BaseModel):
    generated_at: datetime
    entries: list[CapabilityMatrixEntry]


class PermissionFindingItem(BaseModel):
    capability: str
    label: str
    availability_status: PermissionAvailabilityStatus
    required_permission: str
    provider_permission_id: str | None = None
    resource_scope: str
    identity_requiring_access: str
    reason: str
    user_message: str
    supporting_evidence: str | None = None
    last_checked_at: datetime
    recommended_corrective_action: str
    grant_instructions: list[str] = Field(default_factory=list)
    request_eligible: bool = False
    is_mandatory: bool = False
    active_request_id: str | None = None
    active_request_status: str | None = None


class OwnerResolutionResult(BaseModel):
    workload_id: str
    provider: str
    resolved: bool
    job_creator: str | None = None
    job_owner: str | None = None
    runtime_identity: str | None = None
    resource_owner: str | None = None
    source_code_owner: str | None = None
    access_approver_name: str | None = None
    access_approver_email: str | None = None
    cloud_admin_name: str | None = None
    cloud_admin_email: str | None = None
    resolution_source: str
    confidence: str  # "high" | "medium" | "low" | "unresolved"
    evidence: str
    requires_admin_routing: bool = False
    user_message: str


class WorkloadRecommendationItem(BaseModel):
    recommendation_id: str
    category: str
    title: str
    priority: str
    confidence: str
    summary: str
    evidence: str
    implementation_guidance: str
    risks: str
    validation_steps: str
    rollback_considerations: str
    estimated_monthly_savings_usd: float | None = None
    savings_status: str = "unavailable_missing_evidence"
    source: str = "deterministic"


class WorkloadCostAttributionSummary(BaseModel):
    observed_cost_usd: float | None = None
    catalog_estimated_cost_usd: float | None = None
    projected_savings_usd: float | None = None
    realized_savings_usd: float | None = None
    currency: str = "USD"
    availability_status: str
    explanation: str


class NormalizedWorkloadSummary(BaseModel):
    workload_key: str  # composite provider:connection_id:workspace_id:workload_id
    provider: str
    tenant_id: str
    connection_id: str
    account_or_subscription_id: str
    region: str | None = None
    workspace_id: str | None = None
    workspace_name: str | None = None
    workload_id: str
    workload_name: str
    workload_type: str
    owner_summary: OwnerResolutionResult | None = None
    execution_status: str
    avg_duration_seconds: float | None = None
    complexity: str
    optimization_opportunity_count: int = 0
    access_status_summary: str  # "complete" | "partial" | "restricted" | "unknown"
    restricted_capabilities_count: int = 0
    available_capabilities_count: int = 0
    active_request_count: int = 0
    source_availability: str
    permission_availability: str
    cost_attribution: WorkloadCostAttributionSummary
    last_synced_at: datetime | None = None
    data_availability_status: str
    supported_tabs: list[str] = Field(default_factory=list)


class NormalizedWorkloadDetail(BaseModel):
    summary: NormalizedWorkloadSummary
    execution_configuration: dict[str, Any] = Field(default_factory=dict)
    task_dependencies: list[dict[str, Any]] = Field(default_factory=list)
    execution_history: dict[str, Any] = Field(default_factory=dict)
    compute_configuration: dict[str, Any] = Field(default_factory=dict)
    resource_utilization: dict[str, Any] = Field(default_factory=dict)
    permission_findings: list[PermissionFindingItem] = Field(default_factory=list)
    recommendations: list[WorkloadRecommendationItem] = Field(default_factory=list)
    evidence_provenance: list[str] = Field(default_factory=list)


class WorkloadListResponse(BaseModel):
    workloads: list[NormalizedWorkloadSummary]
    total: int
    last_synced_at: datetime | None = None


class WorkloadPermissionsResponse(BaseModel):
    workload_key: str
    workload_id: str
    workload_name: str
    provider: str
    last_checked_at: datetime
    available_capabilities: list[PermissionFindingItem]
    restricted_capabilities: list[PermissionFindingItem]
    unavailable_capabilities: list[PermissionFindingItem]
    unsupported_capabilities: list[PermissionFindingItem]
    owner_resolution: OwnerResolutionResult
    overall_status: str
    user_summary_message: str


class CheckAccessRequest(BaseModel):
    connection_id: str
    workspace_id: str | None = None
    provider: str | None = None
    trigger_source: str = "manual_recheck"

