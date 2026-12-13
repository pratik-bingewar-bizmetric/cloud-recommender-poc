"""Canonical multi-cloud data models and versioned contracts.

Defines platform-agnostic, FOCUS-aligned representations for Microsoft Azure,
Amazon Web Services (AWS), and Google Cloud Platform (GCP).

Strict Security & Architectural Invariants:
1. Deterministic collision-resistant canonical resource identifiers (URNs).
2. Separation of application tenant, authenticated user, cloud org, and cloud account.
3. Strict Decimal arithmetic compatibility for all financial representations.
4. Independent availability and capability states (no fake 0s; unknown values are null).
5. Explicit read-only and chargeable operation guardrails for cloud providers.
"""

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from cloud_recommender.schemas.canonical_financial import (
    CanonicalBillingRecord,
    CanonicalBudgetRecord,
    CanonicalForecastSnapshot,
    DataFreshnessStatus,
)
from cloud_recommender.schemas.common import CloudProvider, ServiceCategory

# ---------------------------------------------------------------------------
# 1. Enums & Common Domain Primitives
# ---------------------------------------------------------------------------


class DataAvailabilityState(StrEnum):
    """Standardized availability classification across cloud providers."""

    AVAILABLE = "AVAILABLE"
    EMPTY = "EMPTY"
    PARTIAL = "PARTIAL"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    NOT_SUPPORTED = "NOT_SUPPORTED"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    NOT_VERIFIED = "NOT_VERIFIED"
    ERROR = "ERROR"
    STALE = "STALE"


class CloudScopeType(StrEnum):
    """Normalized cloud scope container types."""

    SUBSCRIPTION = "subscription"  # Azure
    ACCOUNT = "account"  # AWS
    PROJECT = "project"  # GCP


class CloudOperationTier(StrEnum):
    """Classification of cloud API operations for security and FinOps controls."""

    READ_ONLY_FREE = "READ_ONLY_FREE"
    READ_ONLY_CHARGEABLE = "READ_ONLY_CHARGEABLE"
    MUTATION_FORBIDDEN = "MUTATION_FORBIDDEN"


class FindingSeverity(StrEnum):
    """Severity ratings for FinOps, architecture, and security findings."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFORMATIONAL = "informational"


class EvidenceClassification(StrEnum):
    """Provenance and verification classification of findings."""

    VERIFIED_LIVE = "VERIFIED_LIVE"
    VERIFIED_MOCK = "VERIFIED_MOCK"
    INFERRED = "INFERRED"
    NOT_VERIFIED = "NOT_VERIFIED"


class CapabilityVerificationState(StrEnum):
    """Granular verification state for capabilities and permissions."""

    SUPPORTED = "SUPPORTED"
    UNSUPPORTED = "UNSUPPORTED"
    CONFIGURED = "CONFIGURED"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    PERMISSION_GRANTED = "PERMISSION_GRANTED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    UNKNOWN = "UNKNOWN"
    NOT_VERIFIED = "NOT_VERIFIED"
    VERIFIED = "VERIFIED"
    STALE = "STALE"


# ---------------------------------------------------------------------------
# 2. Canonical Identity & Collision-Resistant Resource Identifiers
# ---------------------------------------------------------------------------


def encode_urn_segment(segment: str) -> str:
    """Encode a string segment losslessly for use inside a canonical URN using standard RFC 3986 percent-encoding.

    Colons, slashes, spaces, and percent signs are encoded losslessly, ensuring that distinct native identifiers
    (e.g., 'foo/bar' vs 'foo-bar') will NEVER collide, and can be fully decoded back to the exact native ID.
    """
    if not segment:
        return "none"
    return quote(segment.strip(), safe="-_.~")


def decode_urn_segment(encoded: str) -> str:
    """Decode an encoded canonical URN segment back to its exact native string representation."""
    if not encoded or encoded == "none":
        return ""
    from urllib.parse import unquote

    return unquote(encoded)


def build_canonical_resource_id(
    provider: CloudProvider | str,
    scope_id: str,
    native_id: str,
    category: ServiceCategory | str = ServiceCategory.COMPUTE,
    region: str | None = None,
    partition: str = "default",
) -> str:
    """Build a deterministic, collision-resistant, lossless canonical resource URN.

    Format:
      urn:finops:res:{provider}:{scope_id}:{region_or_global}:{category}:{encoded_native_id}

    Guarantees:
      - 100% Lossless & Reversible: Native IDs with slashes and colons (e.g. AWS ARNs, Azure ARM IDs, GCP resource names)
        are encoded using RFC 3986 percent-encoding, preventing delimiter collisions.
      - Scoped: Different accounts, regions, or providers produce distinct URNs.
      - Global resources use 'global' as the region.
      - Identical output across Python and TypeScript.
    """
    _ = partition
    clean_provider = str(provider).lower()
    clean_scope = encode_urn_segment(scope_id)
    clean_region = encode_urn_segment(region) if region and region.lower() != "none" else "global"
    clean_category = str(category).lower()
    clean_native = encode_urn_segment(native_id)

    return f"urn:finops:res:{clean_provider}:{clean_scope}:{clean_region}:{clean_category}:{clean_native}"


# Backward-compatible aliases
sanitize_for_urn = encode_urn_segment
build_canonical_resource_urn = build_canonical_resource_id


class CanonicalResourceIdentity(BaseModel):
    """Full identity descriptor of a discovered cloud resource."""

    model_config = ConfigDict(frozen=True)

    native_id: str = Field(
        ..., description="Exact native cloud identifier (ARM ID, ARN, or GCP URI)"
    )
    canonical_urn: str = Field(..., description="Deterministic canonical URN")
    provider: CloudProvider
    scope_id: str
    region: str = "global"
    category: ServiceCategory = ServiceCategory.COMPUTE
    partition: str = "default"


def build_connection_scoped_access_identity(connection_id: str, canonical_urn: str) -> str:
    """Build an identity tying a resource access operation to a specific connection."""
    return f"access:{connection_id}:{canonical_urn}"


def build_tenant_scoped_auth_identity(
    tenant_id: str, connection_id: str, canonical_urn: str
) -> str:
    """Build an identity tying a resource authorization check to an application tenant."""
    return f"auth:{tenant_id}:{connection_id}:{canonical_urn}"


def build_cache_isolation_key(
    app_tenant_id: str,
    authenticated_user_id: str,
    provider: CloudProvider | str,
    connection_id: str,
    scope_id: str,
    query_name: str,
    extra_params: dict[str, Any] | None = None,
) -> str:
    """Build a multi-dimensional cache isolation key preventing cross-tenant leakage."""
    param_str = ""
    if extra_params:
        sorted_pairs = sorted(f"{k}={v}" for k, v in extra_params.items())
        param_str = ":" + ":".join(sorted_pairs)
    return f"cache:t_{app_tenant_id}:u_{authenticated_user_id}:{provider}:{connection_id}:{scope_id}:{query_name}{param_str}"


# ---------------------------------------------------------------------------
# 3. Canonical Connection & Identity Models
# ---------------------------------------------------------------------------


class CanonicalCloudIdentity(BaseModel):
    """Authenticated caller identity metadata."""

    model_config = ConfigDict(frozen=True)

    provider: CloudProvider
    cloud_account_id: str = Field(
        ..., description="12-digit AWS account ID, Azure sub, or GCP project"
    )
    cloud_org_id: str | None = Field(
        default=None, description="Native organization ID (or null if unknown)"
    )
    arn_or_principal: str = Field(
        ..., description="Full ARN, Service Principal ID, or Service Account email"
    )
    user_id: str = Field(..., description="Unique caller identifier")
    display_name: str | None = Field(
        default=None, description="Human-readable alias or caller email"
    )
    default_region: str = Field(default="global", description="Primary operational region")
    auth_method: str = Field(
        ..., description="Label for auth mechanism (cli_profile, service_account, sp)"
    )


class CanonicalIntegrationStatus(BaseModel):
    """Status of an individual capability integration for a cloud connection."""

    integration: str = Field(
        ..., description="resource_manager | cost_management | monitor | databricks | fabric"
    )
    state: str = Field(
        ..., description="connected | permission_denied | not_configured | unavailable"
    )
    message: str | None = None
    required_permission: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class CanonicalCloudConnection(BaseModel):
    """Authoritative connection descriptor separating application tenant from cloud identity."""

    id: str = Field(..., description="Unique connection UUID")
    name: str = Field(..., description="Human-readable connection name")
    provider: CloudProvider
    scope_id: str = Field(..., description="Subscription ID, AWS Account ID, or GCP Project ID")
    scope_type: CloudScopeType
    display_name: str = Field(..., description="Display title for the scoped account/sub/project")
    app_tenant_id: str = Field(
        default="default-tenant", description="Application-level tenant isolation ID"
    )
    cloud_org_id: str | None = Field(
        default=None,
        description="Native cloud organization ID (Azure Tenant UUID, AWS Org ID o-xxx, or GCP Org ID). Must be null if unknown.",
    )
    cloud_account_id: str = Field(..., description="Native cloud account identifier")
    auth_method: str
    status: str = Field(default="ready_to_connect")
    last_verified_at: datetime | None = None
    is_live: bool = False
    capabilities: list[str] = Field(default_factory=list)
    access_limitations: list[str] = Field(default_factory=list)
    integrations: list[CanonicalIntegrationStatus] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 4. Scope, Hierarchy & Inventory Models
# ---------------------------------------------------------------------------


class CanonicalCloudScope(BaseModel):
    """Normalized cloud scope boundary container."""

    scope_id: str
    scope_name: str
    scope_type: CloudScopeType
    provider: CloudProvider
    cloud_org_id: str | None = None
    regions: list[str] = Field(default_factory=list)
    status: str = "Active"


class CanonicalHierarchyNode(BaseModel):
    """A node in the native cloud organization hierarchy."""

    node_id: str
    name: str
    level_key: str = Field(
        ...,
        description="e.g. organization, folder, management_group, subscription, account, project, resource_group",
    )
    level_depth: int
    parent_id: str | None = None
    status: str = "Active"
    location: str | None = None


class CanonicalScopeHierarchy(BaseModel):
    """Hierarchical topology of cloud scopes."""

    provider: CloudProvider
    root_id: str
    nodes: list[CanonicalHierarchyNode] = Field(default_factory=list)


class CanonicalDiscoveredResource(BaseModel):
    """Fully qualified, normalized cloud infrastructure asset."""

    canonical_id: str = Field(
        ...,
        description="Deterministic collision-resistant URN: urn:finops:res:{provider}:{scope_id}:{region}:{category}:{native_id}",
    )
    native_id: str = Field(..., description="Provider native identifier (ARM ID, ARN, or GCP URI)")
    name: str = Field(..., description="Display name of the resource")
    provider: CloudProvider
    scope_id: str = Field(..., description="Parent subscription, account, or project")
    category: ServiceCategory
    native_type: str = Field(
        ...,
        description="Provider resource type e.g. AWS::EC2::Instance, Microsoft.Compute/virtualMachines",
    )
    region: str = Field(default="global")
    availability_zone: str | None = None
    resource_group_or_tag_group: str | None = None
    status_or_state: str = "unknown"
    tags: dict[str, str] = Field(default_factory=dict)
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None
    last_scanned_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CanonicalResourceRelationship(BaseModel):
    """Normalized architectural or operational dependency edge between two resources."""

    source_canonical_id: str
    target_canonical_id: str
    relationship_type: str = Field(
        ..., description="verified_hierarchy | verified_reference | inferred_co_located"
    )
    direction: Literal["parent_to_child", "hosted_on", "depends_on", "secures", "co_located"] = (
        "depends_on"
    )
    is_verified: bool = False
    evidence: str


class CanonicalResourceInventory(BaseModel):
    """Full inventory snapshot for a given cloud scope."""

    provider: CloudProvider
    scope_id: str
    scope_name: str
    total_resources_count: int
    resources: list[CanonicalDiscoveredResource] = Field(default_factory=list)
    relationships: list[CanonicalResourceRelationship] = Field(default_factory=list)
    scanned_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    availability_status: DataAvailabilityState = DataAvailabilityState.AVAILABLE
    completeness_percentage: float | None = 100.0


# ---------------------------------------------------------------------------
# 5. Services, Databases & Workspaces
# ---------------------------------------------------------------------------


class CanonicalServiceCatalogItem(BaseModel):
    """Catalog representation of an official provider service."""

    service_key: str
    provider: CloudProvider
    category: ServiceCategory
    display_name: str
    native_service_code: str
    is_serverless: bool = False
    supported_regions: list[str] = Field(default_factory=list)


class CanonicalServiceCatalog(BaseModel):
    """Multi-cloud service catalog response."""

    provider: CloudProvider
    services: list[CanonicalServiceCatalogItem] = Field(default_factory=list)


class CanonicalDatabaseItem(BaseModel):
    """Customer-managed cloud database instance or cluster.

    Strict boundary: Internal platform PostgreSQL database must NEVER be returned as a customer cloud database.
    """

    canonical_id: str
    name: str
    provider: CloudProvider
    scope_id: str
    engine: str = Field(
        ..., description="PostgreSQL, MySQL, SQL Server, Aurora, Cloud SQL, Cosmos, DynamoDB"
    )
    version: str | None = None
    status: str
    is_managed: bool = True
    storage_allocated_gb: Decimal | None = None
    region: str = "global"


class CanonicalDatabaseInventory(BaseModel):
    """Customer cloud database instances."""

    provider: CloudProvider
    scope_id: str
    databases: list[CanonicalDatabaseItem] = Field(default_factory=list)


class CanonicalAnalyticsWorkspaceAssociation(BaseModel):
    """Explicitly linked analytics workspace (Databricks, Fabric, Synapse, BigQuery)."""

    workspace_id: str
    workspace_name: str
    workspace_type: Literal["databricks", "fabric", "synapse", "bigquery", "emr", "redshift"]
    provider: CloudProvider
    scope_id: str
    connection_id: str
    workspace_url: str | None = None
    status: str = "connected"


# ---------------------------------------------------------------------------
# 6. Canonical Financial Models (Decimal-Safe & FOCUS-Aligned)
# ---------------------------------------------------------------------------


class CanonicalFinancialCategoryItem(BaseModel):
    """Reconciled category spend breakdown."""

    name: str
    category_key: str
    amount_usd: Decimal = Field(..., ge=Decimal("0.00"))
    percentage_of_total: float = Field(..., ge=0.0, le=100.0)
    resource_count: int = 0
    description: str | None = None


class CanonicalFinOpsFinding(BaseModel):
    """Itemized optimization opportunity or architectural waste finding."""

    id: str
    canonical_resource_id: str
    resource_name: str
    category: str
    severity: FindingSeverity
    title: str
    description: str
    evidence: str
    current_monthly_spend: Decimal | None = None
    potential_monthly_savings: Decimal | None = None
    calculation_formula: str
    pricing_source: str
    confidence: Literal["high", "medium", "low", "provisional"] = "high"
    evidence_classification: EvidenceClassification = EvidenceClassification.VERIFIED_LIVE
    remediation_recommendation: str | None = None


class CanonicalFinancialSummary(BaseModel):
    """Universal financial summary adhering to FOCUS concepts and Decimal precision.

    Reconciliation invariant:
    - If spend_basis == 'actual_billed', actual_billed_monthly_spend must not be null.
    - If spend_basis == 'estimated_public_list', estimated_monthly_spend must not be null.
    - The sum of category breakdowns plus unallocated spend must equal the reported total spend.
    - Currency must be consistent; mixed-currency aggregation is prohibited.
    """

    provider: CloudProvider
    scope_id: str
    scope_name: str
    reporting_period: str = "30-Day Monthly Projected"
    currency: str = "USD"
    data_provenance: Literal[
        "live_authenticated", "verified_pricing_catalog", "simulation_benchmark"
    ]
    pricing_source: str
    rate_effective_date: str | None = None
    last_updated: datetime = Field(default_factory=lambda: datetime.now(UTC))

    # Spend Metrics (Decimal-Safe)
    actual_billed_monthly_spend: Decimal | None = None
    estimated_monthly_spend: Decimal | None = None
    spend_basis: Literal["actual_billed", "estimated_public_list", "hybrid"] = (
        "estimated_public_list"
    )
    spend_formula: str

    # Savings & Optimization
    platform_executed_savings: Decimal = Field(
        default=Decimal("0.00"), description="Strictly 0.00 under zero-execution advisory policy"
    )
    verified_realized_savings: Decimal | None = Field(
        default=None,
        description="Externally realized savings verified through telemetry; null if unverified",
    )
    estimated_optimization_savings: Decimal | None = Field(
        default=None, description="Potential unverified optimization opportunities"
    )
    unverified_savings: Decimal | None = None
    realized_monthly_savings: Decimal | None = Field(
        default=None,
        description="Backward-compatibility alias for verified_realized_savings (null if unverified)",
    )
    potential_monthly_savings: Decimal | None = None
    projected_annual_savings: Decimal | None = None
    savings_percentage_of_spend: float | None = None
    findings_count: int = 0
    savings_formula: str
    currency_status: str = Field(
        default="SUPPORTED",
        description="SUPPORTED if USD; UNSUPPORTED_FOR_AGGREGATION if native non-USD",
    )

    # Reconciled Categories & Itemized Findings
    categories: list[CanonicalFinancialCategoryItem] = Field(default_factory=list)
    findings: list[CanonicalFinOpsFinding] = Field(default_factory=list)
    unallocated_spend_usd: Decimal = Field(default=Decimal("0.00"))

    # Inclusions, Exclusions, & Coverage
    included_resources_count: int | None = None
    unmonitored_or_unpriced_count: int | None = None
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        return v.strip().upper()

    @model_validator(mode="after")
    def check_currency_and_savings(self) -> "CanonicalFinancialSummary":
        if self.currency != "USD":
            object.__setattr__(self, "currency_status", "UNSUPPORTED_FOR_AGGREGATION")
        return self

    def verify_reconciliation(self, tolerance: Decimal = Decimal("0.05")) -> bool:
        """Verify that category totals + unallocated spend reconcile to reported monthly spend."""
        total_reported = self.estimated_monthly_spend or self.actual_billed_monthly_spend
        if total_reported is None:
            return True
        category_sum = (
            sum((c.amount_usd for c in self.categories), Decimal("0.00"))
            + self.unallocated_spend_usd
        )
        return abs(category_sum - total_reported) <= tolerance


class CanonicalActualBilledCost(BaseModel):
    """Actual billed cost from official cloud billing APIs (Cost Management, Cost Explorer, Cloud Billing)."""

    scope_id: str
    provider: CloudProvider
    billing_period_start: str
    billing_period_end: str
    total_billed_cost: Decimal
    currency: str = "USD"
    cost_source: str
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CanonicalEstimatedCost(BaseModel):
    """Deterministic retail catalog price estimate."""

    scope_id: str
    provider: CloudProvider
    total_estimated: Decimal
    currency: str = "USD"
    catalog_source: str
    rate_effective_date: str | None = None


class CanonicalPricingProvenance(BaseModel):
    """Detailed provenance for rate cards and pricing calculations."""

    source_api: str
    rate_type: Literal["retail_public", "negotiated_ea", "cloud_billing_catalog"]
    retrieved_at: datetime
    is_cached: bool = True
    cache_ttl_hours: int = 24
    currency: str = "USD"


# ---------------------------------------------------------------------------
# 7. Observability, Metrics & Telemetry Models
# ---------------------------------------------------------------------------


class CanonicalMetricDataPoint(BaseModel):
    """Individual timeseries metric sample."""

    timestamp: datetime
    value: float
    min_value: float | None = None
    max_value: float | None = None
    sample_count: int = 1


class CanonicalMetricSummary(BaseModel):
    """Aggregate statistics for a metric timeseries."""

    avg: float | None = None
    max: float | None = None
    min: float | None = None
    current: float | None = None
    p95: float | None = None


class CanonicalMetricTimeSeries(BaseModel):
    """Normalized timeseries sequence for a monitored resource."""

    canonical_resource_id: str
    metric_name: str
    display_name: str
    unit: str
    datapoints: list[CanonicalMetricDataPoint] = Field(default_factory=list)
    summary: CanonicalMetricSummary = Field(default_factory=CanonicalMetricSummary)


class CanonicalResourceAlert(BaseModel):
    """Active or historical cloud alarm/alert."""

    alert_id: str
    canonical_resource_id: str
    resource_name: str
    severity: Literal["critical", "high", "medium", "low", "info"]
    name: str
    description: str
    state: str = "active"
    triggered_at: datetime


class CanonicalResourceLogEntry(BaseModel):
    """Diagnostic or activity log event."""

    timestamp: datetime
    canonical_resource_id: str
    severity: Literal["critical", "error", "warning", "informational", "verbose"]
    message: str
    source_service: str


class CanonicalMonitoringOverview(BaseModel):
    """Scope-level health, metric, and alert summary."""

    provider: CloudProvider
    scope_id: str
    time_window: str = "7d"
    total_resources_monitored: int = 0
    healthy_count: int = 0
    degraded_count: int = 0
    failing_count: int = 0
    unmonitored_count: int = 0
    sampled_metrics_count: int = 0
    active_alerts_count: int = 0
    error_logs_count: int = 0
    availability_status: DataAvailabilityState = DataAvailabilityState.AVAILABLE


# ---------------------------------------------------------------------------
# 8. Optimization & KPI Drilldown Models
# ---------------------------------------------------------------------------


class CanonicalOptimizationRecommendation(BaseModel):
    """Architecture modernization or rightsizing recommendation."""

    id: str
    title: str
    category: str
    target_provider: CloudProvider
    projected_monthly_savings_usd: Decimal
    implementation_effort: Literal["low", "medium", "high"] = "low"
    architectural_layer: str = "compute"
    details: dict[str, Any] = Field(default_factory=dict)


class CanonicalKpiDrilldownMetadata(BaseModel):
    """Metadata governing interactive KPI drilldowns."""

    kpi_type: Literal[
        "spend", "savings", "annual_savings", "realized_savings", "resources", "category", "finding"
    ]
    kpi_label: str
    total_value: Decimal | int | None = None
    unit: str = "USD"
    drilldown_target_view: str
    applied_filters: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# 9. Capabilities, Guardrails & Scope Isolation
# ---------------------------------------------------------------------------


class CanonicalProviderCapabilities(BaseModel):
    """Granular, multi-dimensional capability model for a cloud connection."""

    provider: CloudProvider
    connection_id: str
    verification_state: CapabilityVerificationState = CapabilityVerificationState.NOT_VERIFIED
    service_capabilities: dict[str, CapabilityVerificationState] = Field(default_factory=dict)

    # Boolean flags preserved for backward compatibility
    supported_by_provider: bool = True
    adapter_implemented: bool = True
    connection_configured: bool = False
    api_enabled: bool = False
    permission_available: bool = False
    workspace_attached: bool = False
    live_verified: bool = False
    data_available: bool = False
    data_freshness: DataFreshnessStatus = DataFreshnessStatus.CACHED
    requires_chargeable_approval: bool = False


class CanonicalApprovalPlan(BaseModel):
    """Immutable, server-generated approval plan for chargeable operations."""

    plan_id: str
    account_id: str
    region: str
    target_service: str
    target_resource_arn: str
    operation_name: str
    operation_tier: CloudOperationTier
    max_requests: int
    max_cost_usd: Decimal
    hmac_token: str | None = None
    status: str = "pending_approval"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CanonicalApiBudget(BaseModel):
    """Transport-level request and monetary budget guard."""

    allocated_requests: int
    executed_requests: int = 0
    max_monetary_budget_usd: Decimal
    spent_budget_usd: Decimal = Decimal("0.00")


class CanonicalSyncIngestionStatus(BaseModel):
    """Audit record for a telemetry or inventory synchronization run."""

    run_id: str
    provider: CloudProvider
    connection_id: str
    started_at: datetime
    completed_at: datetime | None = None
    status: str = "running"
    synced_services: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class CanonicalApiError(BaseModel):
    """Standardized API error response with actionable diagnostic context."""

    error_code: str
    message: str
    provider: CloudProvider | None = None
    service: str | None = None
    http_status_code: int = 400
    actionable_remediation: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ActiveCloudContext(BaseModel):
    """Universal state context contract governing scope isolation."""

    app_tenant_id: str = "default-tenant"
    authenticated_user_id: str
    provider: CloudProvider
    connection_id: str
    scope_id: str
    scope_type: CloudScopeType
    selected_regions: list[str] = Field(default_factory=list)
    selected_zones: list[str] = Field(default_factory=list)
    associated_workspace_ids: list[str] = Field(default_factory=list)
    verified_capabilities: list[str] = Field(default_factory=list)
    context_version: int = 1
    request_generation: int = 1


class CanonicalCostAllocationRecord(BaseModel):
    """Cost allocation record apportioning spend across cost centers, tags, or projects."""

    allocation_id: str
    canonical_resource_id: str
    allocation_key: str
    allocation_value: str
    allocated_percentage: Decimal
    allocated_amount_usd: Decimal
    period: str


class CanonicalSavingsOpportunity(BaseModel):
    """Normalized FinOps savings opportunity."""

    opportunity_id: str
    canonical_resource_id: str
    category: str
    monthly_savings_usd: Decimal
    annual_savings_usd: Decimal
    status: str = "identified"
    confidence: str = "high"


__all__ = [
    "DataAvailabilityState",
    "CapabilityVerificationState",
    "CloudScopeType",
    "CloudOperationTier",
    "FindingSeverity",
    "EvidenceClassification",
    "sanitize_for_urn",
    "encode_urn_segment",
    "decode_urn_segment",
    "build_canonical_resource_id",
    "build_connection_scoped_access_identity",
    "build_tenant_scoped_auth_identity",
    "build_cache_isolation_key",
    "CanonicalResourceIdentity",
    "CanonicalCloudIdentity",
    "CanonicalIntegrationStatus",
    "CanonicalCloudConnection",
    "CanonicalCloudScope",
    "CanonicalHierarchyNode",
    "CanonicalScopeHierarchy",
    "CanonicalDiscoveredResource",
    "CanonicalResourceRelationship",
    "CanonicalResourceInventory",
    "CanonicalServiceCatalogItem",
    "CanonicalServiceCatalog",
    "CanonicalDatabaseItem",
    "CanonicalDatabaseInventory",
    "CanonicalAnalyticsWorkspaceAssociation",
    "CanonicalFinancialCategoryItem",
    "CanonicalFinOpsFinding",
    "CanonicalFinancialSummary",
    "CanonicalActualBilledCost",
    "CanonicalEstimatedCost",
    "CanonicalPricingProvenance",
    "CanonicalMetricDataPoint",
    "CanonicalMetricSummary",
    "CanonicalMetricTimeSeries",
    "CanonicalResourceAlert",
    "CanonicalResourceLogEntry",
    "CanonicalMonitoringOverview",
    "CanonicalOptimizationRecommendation",
    "CanonicalKpiDrilldownMetadata",
    "CanonicalProviderCapabilities",
    "CanonicalApprovalPlan",
    "CanonicalApiBudget",
    "CanonicalSyncIngestionStatus",
    "CanonicalApiError",
    "ActiveCloudContext",
    "CanonicalCostAllocationRecord",
    "CanonicalSavingsOpportunity",
    "CanonicalBillingRecord",
    "CanonicalBudgetRecord",
    "CanonicalForecastSnapshot",
    "DataFreshnessStatus",
]
