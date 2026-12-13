"""Pydantic domain schemas for Databricks Compute and Cost Intelligence (Phase D5)."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field


class D5ComputeType(StrEnum):
    """Canonical Databricks compute classification."""

    SERVERLESS = "SERVERLESS"
    AUTOMATED_JOB_COMPUTE = "AUTOMATED_JOB_COMPUTE"
    ALL_PURPOSE = "ALL_PURPOSE"
    SQL_WAREHOUSE = "SQL_WAREHOUSE"
    SHARED_JOB_CLUSTER = "SHARED_JOB_CLUSTER"
    UNKNOWN = "UNKNOWN"


class TelemetryCoverageStatus(StrEnum):
    """Explicit utilization or billing telemetry availability state."""

    AVAILABLE = "AVAILABLE"
    UNSUPPORTED_SERVERLESS = "UNSUPPORTED_SERVERLESS"
    UNAVAILABLE_NO_PERMISSION = "UNAVAILABLE_NO_PERMISSION"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    NO_DATA = "NO_DATA"


class UsageRecordType(StrEnum):
    """Billing usage record type supporting retractions and restatements."""

    ORIGINAL = "ORIGINAL"
    RETRACTION = "RETRACTION"
    RESTATEMENT = "RESTATEMENT"


class AttributionPriority(StrEnum):
    """4-tier cost attribution hierarchy."""

    P1_DIRECT_BILLING_ID = "P1_DIRECT_BILLING_ID"
    P2_COMPUTE_TIME_CORRELATION = "P2_COMPUTE_TIME_CORRELATION"
    P3_SHARED_COMPUTE_ALLOCATED = "P3_SHARED_COMPUTE_ALLOCATED"
    P4_UNATTRIBUTED = "P4_UNATTRIBUTED"


class CostValueStatus(StrEnum):
    """Precision status of a financial attribution record."""

    ACTUAL = "ACTUAL"
    ESTIMATED = "ESTIMATED"
    ALLOCATED = "ALLOCATED"
    UNAVAILABLE = "UNAVAILABLE"


class ComputeResourceSnapshot(BaseModel):
    """Normalized compute configuration snapshot (configured or historical run)."""

    workspace_id: str
    job_id: str | None = None
    job_name: str | None = None
    task_key: str | None = None
    run_id: str | None = None
    cluster_id: str | None = None
    compute_name: str | None = None
    compute_type: D5ComputeType = D5ComputeType.UNKNOWN
    runtime_version: str | None = None
    driver_node_type: str | None = None
    worker_node_type: str | None = None
    fixed_worker_count: int | None = None
    autoscale_min_workers: int | None = None
    autoscale_max_workers: int | None = None
    cloud_provider: str = "aws"
    region: str | None = None
    availability_zone: str | None = None
    spot_policy: str = "UNKNOWN"
    on_demand_fallback: bool | None = None
    auto_termination_minutes: int | None = None
    photon_enabled: bool | None = None
    performance_target: str | None = None
    instance_pool_id: str | None = None
    compute_policy_id: str | None = None
    is_historical_run_compute: bool = False
    observed_at: datetime


class ComputeUtilizationObservation(BaseModel):
    """Node-level utilization observation (never inferred from runtime)."""

    workspace_id: str
    cluster_id: str | None = None
    job_id: str | None = None
    run_id: str | None = None
    observation_window: str
    telemetry_status: TelemetryCoverageStatus = TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION
    status_reason: str = ""
    cpu_utilization_pct: float | None = None
    cpu_user_pct: float | None = None
    cpu_system_pct: float | None = None
    cpu_idle_pct: float | None = None
    cpu_iowait_pct: float | None = None
    memory_utilization_pct: float | None = None
    memory_pressure_events: int | None = None
    network_throughput_mbps: float | None = None
    disk_utilization_pct: float | None = None
    active_workers: int | None = None
    active_drivers: int | None = None
    startup_overhead_seconds: float | None = None
    idle_compute_seconds: float | None = None
    freshness_at: datetime | None = None


class DbuUsageRecord(BaseModel):
    """Authorized Databricks billing usage record with retraction/restatement support."""

    account_id: str
    workspace_id: str
    usage_record_id: str
    sku_name: str
    usage_unit: str = "DBU"
    usage_quantity: Decimal
    usage_start_time: datetime
    usage_end_time: datetime
    cloud_provider: str = "aws"
    product_features: dict[str, str] = Field(default_factory=dict)
    billing_origin: str | None = None
    job_id: str | None = None
    run_id: str | None = None
    cluster_id: str | None = None
    warehouse_id: str | None = None
    tags: dict[str, str] = Field(default_factory=dict)
    record_type: UsageRecordType = UsageRecordType.ORIGINAL
    correction_of_record_id: str | None = None


class SkuPricingRecord(BaseModel):
    """Time-effective Databricks catalog SKU pricing record."""

    cloud_provider: str
    sku_name: str
    usage_unit: str = "DBU"
    currency: str = "USD"
    list_price_usd: Decimal
    effective_start: datetime
    effective_end: datetime | None = None


class CostAttributionRecord(BaseModel):
    """Job- and task-level cost attribution record with explicit methodology and reconciliation."""

    workspace_id: str
    job_id: str | None = None
    job_name: str | None = None
    task_key: str | None = None
    run_id: str | None = None
    sku_name: str | None = None
    attribution_priority: AttributionPriority
    cost_status: CostValueStatus
    dbu_quantity: Decimal | None = None
    catalog_estimated_cost_usd: Decimal | None = None
    invoiced_cost_usd: Decimal | None = None
    cloud_infra_cost_usd: Decimal | None = None
    shared_allocated_cost_usd: Decimal | None = None
    unattributed_cost_usd: Decimal | None = None
    currency: str = "USD"
    methodology: str
    confidence: str
    limitations: str | None = None


class CostReconciliationSummary(BaseModel):
    """Reconciliation check ensuring sum(attributed) + unattributed == total_catalog_cost."""

    total_usage_records: int = 0
    total_dbu_quantity: Decimal = Decimal("0")
    total_catalog_estimated_cost_usd: Decimal = Decimal("0")
    total_attributed_cost_usd: Decimal = Decimal("0")
    total_unattributed_cost_usd: Decimal = Decimal("0")
    missing_price_records_count: int = 0
    reconciled: bool = True
    discrepancy_usd: Decimal = Decimal("0")
    notes: str = ""


class SystemTableAccessAssessment(BaseModel):
    """Least-privilege access assessment for a Databricks system table (zero SQL)."""

    table_name: str
    exists: bool = False
    use_catalog_granted: bool = False
    use_schema_granted: bool = False
    select_granted: bool = False
    status: str = "PERMISSION_DENIED"
    error_detail: str | None = None


class ComputePerformanceResponse(BaseModel):
    """Persisted Compute Performance API response."""

    connection_id: str
    workspace_id: str
    workspace_url: str
    data_source: str = "persisted_postgresql"
    persistence_verified: bool = False
    retrieved_at: datetime
    total_compute_snapshots: int = 0
    serverless_count: int = 0
    automated_job_compute_count: int = 0
    all_purpose_count: int = 0
    sql_warehouse_count: int = 0
    unknown_compute_count: int = 0
    unique_physical_compute_count: int = 0
    telemetry_coverage: TelemetryCoverageStatus = TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION
    telemetry_note: str = ""
    snapshots: list[ComputeResourceSnapshot] = Field(default_factory=list)
    utilization_observations: list[ComputeUtilizationObservation] = Field(default_factory=list)
    system_tables_access: list[SystemTableAccessAssessment] = Field(default_factory=list)


class CostAnalysisResponse(BaseModel):
    """Persisted Cost Analysis API response."""

    connection_id: str
    workspace_id: str
    workspace_url: str
    data_source: str = "persisted_postgresql"
    persistence_verified: bool = False
    retrieved_at: datetime
    billing_coverage: TelemetryCoverageStatus = TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION
    pricing_coverage: TelemetryCoverageStatus = TelemetryCoverageStatus.UNAVAILABLE_NO_PERMISSION
    approval_required_for_live_sql: bool = True
    warehouse_id: str | None = None
    warehouse_state: str | None = None
    total_dbu_quantity: Decimal | None = None
    total_catalog_estimated_cost_usd: Decimal | None = None
    total_invoiced_cost_usd: Decimal | None = None
    total_cloud_infra_cost_usd: Decimal | None = None
    total_unattributed_cost_usd: Decimal | None = None
    reconciliation: CostReconciliationSummary | None = None
    attributions: list[CostAttributionRecord] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)

