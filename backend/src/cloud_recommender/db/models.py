"""SQLAlchemy 2.0 declarative ORM models for WorkloadProfile and Service Catalog."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import JSON, TypeDecorator


class Base(DeclarativeBase):
    """Base declarative class for all SQLAlchemy ORM entities."""

    pass


# Cross-dialect JSON type: uses JSONB on PostgreSQL, standard JSON elsewhere (e.g. SQLite tests)
JSONType = JSON().with_variant(JSONB, "postgresql")


class GUID(TypeDecorator[uuid.UUID]):
    """Platform-independent GUID/UUID type.

    Uses PostgreSQL native UUID type, falls back to CHAR(36) on SQLite.
    """

    impl = String(36)
    cache_ok = True

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PG_UUID(as_uuid=True))
        return dialect.type_descriptor(String(36))

    def process_bind_param(self, value: Any, dialect: Any) -> Any:
        if value is None:
            return value
        if isinstance(value, uuid.UUID):
            return str(value) if dialect.name != "postgresql" else value
        return str(value) if dialect.name != "postgresql" else uuid.UUID(str(value))

    def process_result_value(self, value: Any, _dialect: Any) -> uuid.UUID | None:
        if value is None:
            return value
        if isinstance(value, uuid.UUID):
            return value
        return uuid.UUID(str(value))


class WorkloadProfileModel(Base):
    """PostgreSQL entity for storing user-submitted workload requirement profiles."""

    __tablename__ = "workload_profiles"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
        doc="Globally unique stable UUID for the workload profile.",
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
        doc="Name of the application project.",
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        doc="Detailed functional description or requirement text.",
    )
    category: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
        doc="Workload archetype category (e.g. 'web_app', 'microservices').",
    )

    # Traffic and throughput
    target_traffic_rps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    monthly_active_users: Mapped[int | None] = mapped_column(Integer, nullable=True)
    peak_multiplier: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)

    # Availability and resilience
    target_sla_percentage: Mapped[Decimal | None] = mapped_column(Numeric(5, 3), nullable=True)
    high_availability: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    multi_region: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rpo_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rto_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Compliance and data
    compliance_frameworks: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    data_classification: Mapped[str | None] = mapped_column(String(100), nullable=True)
    storage_volume_gb: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    monthly_data_egress_gb: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    database_type: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # Geographic region targeting
    primary_region: Mapped[str | None] = mapped_column(String(100), nullable=True)
    target_regions: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)

    # Financial bounds
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    max_monthly_budget: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    cost_buffer_percentage: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), default=Decimal("15.00"), nullable=False
    )
    estimation_assumptions: Mapped[dict[str, str]] = mapped_column(
        JSONType, default=dict, nullable=False
    )

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    __table_args__ = (Index("ix_workload_category_created", "category", "created_at"),)


class CloudServiceCatalogModel(Base):
    """PostgreSQL entity for normalized cloud service catalog entries (Azure, AWS, GCP)."""

    __tablename__ = "cloud_service_catalog"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
        doc="Internal primary key UUID.",
    )
    provider: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        index=True,
        doc="Cloud provider ('azure', 'aws', 'gcp').",
    )
    service_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
        doc="Provider-native service identifier (e.g. 'azure-container-apps').",
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        doc="Official marketing display name.",
    )
    category: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
        doc="Service architectural category ('compute', 'database', etc.).",
    )
    description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        doc="Service architectural description.",
    )
    supported_regions: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    supported_compliance: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    sla_percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_serverless: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    pricing_unit: Mapped[str | None] = mapped_column(String(100), nullable=True)
    measurement_metric: Mapped[str | None] = mapped_column(String(100), nullable=True)
    documentation_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    pricing_source_type: Mapped[str] = mapped_column(
        String(100), default="curated_fixture", nullable=False
    )
    pricing_reference_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    dataset_version: Mapped[str] = mapped_column(String(50), default="1.0.0", nullable=False)
    retrieval_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    provenance: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="fixture", nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("provider", "service_id", name="uq_provider_service_id"),
        Index("ix_catalog_provider_category", "provider", "category"),
    )


class ResourceConfigurationModel(Base):
    """SQLAlchemy entity for persisting multi-cloud resource selection configurations."""

    __tablename__ = "resource_configurations"

    configuration_id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
        doc="Unique identifier for this configuration instance.",
    )
    connection_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
        doc="Associated cloud connection identifier.",
    )
    provider: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        index=True,
        doc="Cloud provider ('azure', 'gcp', 'aws').",
    )
    configuration_version: Mapped[int] = mapped_column(
        Integer,
        default=1,
        nullable=False,
        doc="Monotonically increasing version number for this connection.",
    )
    active_status: Mapped[str] = mapped_column(
        String(20),
        default="active",
        nullable=False,
        index=True,
        doc="Lifecycle status: 'active', 'archived', 'draft'.",
    )
    created_by: Mapped[str] = mapped_column(
        String(100),
        default="system",
        nullable=False,
        doc="User or service identity creating this configuration.",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    scope_items: Mapped[list["ConfiguredScopeItemModel"]] = relationship(
        "ConfiguredScopeItemModel",
        back_populates="configuration",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_config_conn_active", "connection_id", "active_status"),
        Index("ix_config_conn_version", "connection_id", "configuration_version"),
    )


class ConfiguredScopeItemModel(Base):
    """SQLAlchemy entity for individual hierarchical scope items within a configuration."""

    __tablename__ = "configured_scope_items"

    item_id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
        doc="Unique identifier for this scope item record.",
    )
    configuration_id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        ForeignKey("resource_configurations.configuration_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="Foreign key referencing the parent configuration.",
    )
    scope_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
        doc="Hierarchical scope type (subscription, resource_group, resource, databricks_workspace).",
    )
    scope_identifier: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        index=True,
        doc="Full provider-native resource or scope identifier.",
    )
    parent_scope_identifier: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        index=True,
        doc="Direct parent scope identifier in hierarchy.",
    )
    display_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        doc="Human-readable label for this scope.",
    )
    resource_type: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
        index=True,
        doc="Provider resource type classification.",
    )
    region: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        doc="Deployment region.",
    )
    selection_state: Mapped[str] = mapped_column(
        String(20),
        default="included",
        nullable=False,
        doc="Selection directive: 'included', 'excluded', 'all_children'.",
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType,
        default=dict,
        nullable=False,
        doc="Provider metadata including Databricks workspace URL, sku, and properties.",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    configuration: Mapped["ResourceConfigurationModel"] = relationship(
        "ResourceConfigurationModel",
        back_populates="scope_items",
    )

    __table_args__ = (
        Index("ix_scope_item_config_scope", "configuration_id", "scope_identifier"),
        Index("ix_scope_item_parent", "configuration_id", "parent_scope_identifier"),
    )


class IngestionRunModel(Base):
    """SQLAlchemy entity for tracking scope-aware ingestion runs with configuration lineage."""

    __tablename__ = "ingestion_runs"

    run_id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
        doc="Unique identifier for this ingestion execution run.",
    )
    connection_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
        doc="Associated cloud connection identifier.",
    )
    provider: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        index=True,
        doc="Cloud provider ('azure', 'gcp', 'aws').",
    )
    configuration_id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        nullable=False,
        index=True,
        doc="Configuration revision ID governing this ingestion run.",
    )
    configuration_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        doc="Configuration revision version number enforced during this run.",
    )
    status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        nullable=False,
        index=True,
        doc="Execution lifecycle status: pending, running, completed, partial_failure, failed.",
    )
    triggered_by: Mapped[str] = mapped_column(
        String(100),
        default="user",
        nullable=False,
        doc="Trigger source: user, schedule, or api.",
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        doc="Timestamp when ingestion run completed or terminated.",
    )
    total_resources_scoped: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
        doc="Count of resources scoped for this run.",
    )
    successful_resources_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
        doc="Count of resources successfully ingested.",
    )
    failed_resources_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
        doc="Count of resources that encountered extraction errors.",
    )
    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        doc="Top-level error message or diagnostics if run failed.",
    )
    scope_snapshot_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType,
        default=dict,
        nullable=False,
        doc="Snapshot of selected resource IDs and workspace IDs at run initialization.",
    )

    resource_records: Mapped[list["IngestionResourceRecordModel"]] = relationship(
        "IngestionResourceRecordModel",
        back_populates="run",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_ingest_run_conn_status", "connection_id", "status"),
        Index("ix_ingest_run_conn_version", "connection_id", "configuration_version"),
    )


class IngestionResourceRecordModel(Base):
    """SQLAlchemy entity for per-resource execution records within an ingestion run."""

    __tablename__ = "ingestion_resource_records"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
        doc="Unique identifier for this resource ingestion record.",
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        ForeignKey("ingestion_runs.run_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="Foreign key to the parent ingestion run.",
    )
    resource_id: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        index=True,
        doc="Provider-native resource identifier (e.g. ARM ID).",
    )
    resource_type: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
        doc="ARM or cloud resource type.",
    )
    region: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        doc="Deployment region.",
    )
    status: Mapped[str] = mapped_column(
        String(30),
        default="success",
        nullable=False,
        doc="Per-resource extraction outcome: success, failed, skipped.",
    )
    inventory_extracted: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        doc="Whether configuration/inventory was extracted.",
    )
    cost_extracted: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        doc="Whether cost telemetry was extracted.",
    )
    metrics_extracted: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        doc="Whether performance metrics were extracted.",
    )
    extracted_records_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
        doc="Count of metrics/cost records extracted.",
    )
    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        doc="Error message if this resource failed extraction.",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )

    run: Mapped["IngestionRunModel"] = relationship(
        "IngestionRunModel",
        back_populates="resource_records",
    )

    __table_args__ = (Index("ix_ingest_res_run_status", "run_id", "status"),)


class BillingUsageRecordModel(Base):
    """Normalized usage record from system.billing.usage with exact idempotency key."""

    __tablename__ = "billing_usage_records"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
        doc="Surrogate key (M7.1): record_id alone is NOT assumed unique across corrections.",
    )
    record_id: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        index=True,
        doc="Source billing event ID. Corrections may share it; see source_row_hash.",
    )
    source_row_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        doc="sha256 of the PROVISIONAL row identity (workspace, record_id, sku, record_type, window, unit, quantity).",
    )
    tenant_id: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        default="default",
        index=True,
        doc="Tenant isolation key for RLS and multi-tenant scoping.",
    )
    source_namespace: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        doc="Authoritative source namespace (e.g. databricks.system.billing.usage).",
    )
    record_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        doc="Monotonic source revision for ORIGINAL/RETRACTION/RESTATEMENT tracking.",
    )
    charge_ownership_key: Mapped[str | None] = mapped_column(
        String(256),
        nullable=True,
        index=True,
        doc="Canonical charge ownership key preventing account-wide double-counting.",
    )
    workspace_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
        doc="Databricks workspace ID.",
    )
    account_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        doc="Databricks account ID.",
    )
    sku_name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        index=True,
        doc="Commercial billing SKU name.",
    )
    cloud: Mapped[str] = mapped_column(
        String(50),
        default="azure",
        nullable=False,
        doc="Cloud provider ('azure', 'aws', 'gcp').",
    )
    usage_start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        doc="Start of the metering interval.",
    )
    usage_end_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        doc="End of the metering interval.",
    )
    usage_date: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        index=True,
        doc="Usage date YYYY-MM-DD.",
    )
    usage_unit: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="DBU",
        doc="Usage measurement unit (DBU, BYTE_HOURS). Strict unit separation.",
    )
    usage_quantity: Mapped[Decimal] = mapped_column(
        Numeric(38, 18),
        nullable=False,
        doc="Metered quantity at source precision decimal(38,18); negative = retraction.",
    )
    record_type: Mapped[str] = mapped_column(
        String(50),
        default="original",
        nullable=False,
        doc="Record type: original, retraction, correction.",
    )
    ingestion_date: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        doc="System Tables ingestion date YYYY-MM-DD.",
    )
    billing_origin_product: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        doc="Originating product family e.g. JOBS, SQL, ALL_PURPOSE.",
    )
    product_features_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType,
        default=dict,
        nullable=False,
        doc="Detailed product features payload.",
    )
    usage_metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType,
        default=dict,
        nullable=False,
        doc="Resource metadata including cluster_id, warehouse_id, job_id, endpoint_id.",
    )
    custom_tags_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType,
        default=dict,
        nullable=False,
        doc="FinOps tags attached to compute resource.",
    )
    effective_cost: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18),
        nullable=True,
        doc="LIST_PRICE_ESTIMATE (quantity x list rate, full precision); null if unmatched.",
    )
    cost_basis: Mapped[str] = mapped_column(
        String(32),
        default="METERED_USAGE",
        nullable=False,
        doc="METERED_USAGE | LIST_PRICE_ESTIMATE | AZURE_INVOICED (reserved).",
    )
    match_status: Mapped[str] = mapped_column(
        String(32),
        default="NO_PRICE",
        nullable=False,
        doc="MATCHED | NO_PRICE | UNIT_MISMATCH | AMBIGUOUS.",
    )
    price_tier: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resource_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    pricing_matched: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        doc="Whether an exact price interval matched this usage record.",
    )
    currency: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
        doc="Currency of matched pricing (null when unpriced).",
    )
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_billing_usage_ws_date", "workspace_id", "usage_date"),
        Index("ix_billing_usage_sku_unit", "sku_name", "usage_unit"),
        Index("ix_billing_usage_ws_resource", "workspace_id", "resource_type", "resource_id"),
        UniqueConstraint("workspace_id", "source_row_hash", name="uq_billing_usage_row_identity"),
    )


class BillingPriceRecordModel(Base):
    """Published list price record from system.billing.list_prices."""

    __tablename__ = "billing_price_records"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
    )
    sku_name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        index=True,
        doc="Commercial SKU name.",
    )
    cloud: Mapped[str] = mapped_column(
        String(50),
        default="azure",
        nullable=False,
        doc="Cloud provider ('azure', 'aws', 'gcp').",
    )
    currency_code: Mapped[str] = mapped_column(
        String(10),
        default="USD",
        nullable=False,
        doc="Currency code (USD, EUR, GBP).",
    )
    account_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    tenant_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", index=True
    )
    price_default: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18),
        nullable=True,
        doc="pricing.default from system.billing.list_prices.",
    )
    price_promotional: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18),
        nullable=True,
        doc="pricing.promotional.default.",
    )
    price_effective_list: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18),
        nullable=True,
        doc="pricing.effective_list.default.",
    )
    usage_unit: Mapped[str] = mapped_column(
        String(50),
        default="DBU",
        nullable=False,
        doc="Unit of measurement that is monetised (source column usage_unit).",
    )
    price_start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        doc="Start of price validity interval.",
    )
    price_end_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        doc="End of price validity interval; null if currently active.",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_billing_price_sku_cloud", "sku_name", "cloud", "currency_code"),
        # Functional unique index: a NULL account_id must not defeat uniqueness (PostgreSQL
        # treats NULLs as distinct in a plain UNIQUE constraint).
        Index(
            "uq_billing_price_identity",
            text("COALESCE(account_id, '')"),
            "sku_name",
            "cloud",
            "currency_code",
            "usage_unit",
            "price_start_time",
            unique=True,
        ),
    )


class BillingIngestionRunModel(Base):
    """Historical execution record of a billing ingestion run."""

    __tablename__ = "billing_ingestion_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
    )
    run_id: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        unique=True,
        index=True,
        doc="Authoritative run identifier.",
    )
    workspace_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )
    source_table: Mapped[str] = mapped_column(
        String(128),
        default="system.billing.usage",
        nullable=False,
    )
    requested_period_start: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    requested_period_end: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        default="pending",
        nullable=False,
        index=True,
        doc="Run status: pending, running, completed, incomplete, failed, approval_required.",
    )
    extracted_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    inserted_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    retraction_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shared_record_id_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    result_complete: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_token: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )


class BillingReconciliationResultModel(Base):
    """Audit record capturing mathematical reconciliation between usage and pricing."""

    __tablename__ = "billing_reconciliation_results"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
    )
    workspace_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )
    reconciliation_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )
    reconciliation_status: Mapped[str] = mapped_column(
        String(32),
        default="RECONCILED",
        nullable=False,
    )
    usage_record_count: Mapped[int] = mapped_column(Integer, nullable=False)
    price_record_count: Mapped[int] = mapped_column(Integer, nullable=False)
    matched_records_count: Mapped[int] = mapped_column(Integer, nullable=False)
    unmatched_records_count: Mapped[int] = mapped_column(Integer, nullable=False)
    retraction_records_count: Mapped[int] = mapped_column(Integer, nullable=False)
    gross_dbu: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    retraction_dbu: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    net_dbu: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    gross_cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    net_cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    audit_notes_json: Mapped[list[str]] = mapped_column(
        JSONType,
        default=list,
        nullable=False,
    )


class BillingSourceCheckpointModel(Base):
    """Watermark checkpoint tracking ingestion progress across System Tables."""

    __tablename__ = "billing_source_checkpoints"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
    )
    workspace_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )
    table_name: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )
    high_watermark_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    latest_usage_date: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )
    records_ingested_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_checkpoint_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("workspace_id", "table_name", name="uq_billing_checkpoint_ws_tbl"),
    )


class BillingScopeSnapshotModel(Base):
    """Point-in-time snapshot of discovered resources for scope attribution."""

    __tablename__ = "billing_scope_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
    )
    workspace_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )
    snapshot_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )
    resource_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    active_clusters: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    active_warehouses: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    active_endpoints: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    active_jobs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    snapshot_data_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType,
        default=dict,
        nullable=False,
    )


class BillingCalculationVersionModel(Base):
    """Audit table for FinOps formula versions, rate card profiles and rounding rules."""

    __tablename__ = "billing_calculation_versions"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
    )
    version_tag: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        doc="Version identifier e.g. 'v3H.1-canonical-decimal'.",
    )
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    formula_definition: Mapped[str] = mapped_column(Text, nullable=False)
    rounding_policy: Mapped[str] = mapped_column(
        String(64),
        default="ROUND_HALF_UP_2DP",
        nullable=False,
    )
    currency_conversion_method: Mapped[str] = mapped_column(
        String(64),
        default="EXACT_SOURCE_CURRENCY",
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class BillingApprovalTokenModel(Base):
    """Audit and replay-prevention ledger for cryptographically signed Databricks execution tokens."""

    __tablename__ = "billing_approval_tokens"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        primary_key=True,
        default=uuid.uuid4,
    )
    token_id: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        unique=True,
        index=True,
        doc="Cryptographic token identifier / nonce hash",
    )
    approver_sub: Mapped[str] = mapped_column(
        String(256),
        nullable=False,
        doc="Subject identifier of authorized administrator approving live query execution",
    )
    approver_roles: Mapped[list[str]] = mapped_column(
        JSONType,
        default=list,
        nullable=False,
        doc="Roles held by approver (must include FinOpsAdmin)",
    )
    workspace_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )
    warehouse_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )
    query_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        doc="SHA-256 hash of exact approved read-only SQL query",
    )
    date_start: Mapped[str | None] = mapped_column(String(32), nullable=True)
    date_end: Mapped[str | None] = mapped_column(String(32), nullable=True)
    allowed_tables: Mapped[list[str]] = mapped_column(
        JSONType,
        default=list,
        nullable=False,
    )
    requested_operation: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        default="READ_ONLY_SYSTEM_TABLES_SELECT",
    )
    nonce: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )
    kid: Mapped[str] = mapped_column(
        String(64),
        default="k1-2026",
        nullable=False,
    )
    max_rows: Mapped[int] = mapped_column(
        Integer,
        default=1000,
        nullable=False,
    )
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    is_consumed: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        index=True,
    )
    approval_purpose: Mapped[str] = mapped_column(
        String(256),
        nullable=False,
        default="Ingest verified billing usage and price records into FinOps Command Center",
    )

    __table_args__ = (
        Index("ix_billing_approval_token_status", "is_consumed", "expires_at"),
        Index("ix_billing_approval_token_wh_qhash", "warehouse_id", "query_hash"),
        UniqueConstraint("nonce", name="uq_billing_approval_tokens_nonce"),
    )


class CloudConnectionModel(Base):
    """Owner-bound persistent cloud connection with an encrypted credential.

    ``owner_tid``/``owner_oid`` come from the validated application token (never from the request).
    The client secret is stored only as AES-256-GCM ciphertext (``secret_ciphertext``) whose AAD
    binds it to this row id and the owner; the plaintext never reaches the database or any API.
    """

    __tablename__ = "cloud_connections"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    owner_tid: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_oid: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    auth_method: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    scope_id: Mapped[str] = mapped_column(String(150), nullable=False)
    credential_tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    credential_client_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    secret_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    secret_kid: Mapped[str | None] = mapped_column(String(100), nullable=True)
    integration_config: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False, default=dict
    )
    last_validation: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="connected")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    last_validated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    credential_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Lifecycle / autonomous-auth columns added by migration 2026_12_17_0029 (the repository
    # reads and writes them; they must be mapped or SQL-backed connection creation fails).
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    role_arn: Mapped[str | None] = mapped_column(String(256), nullable=True)
    selected_scopes: Mapped[list[str] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=True
    )
    selected_regions: Mapped[list[str] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=True
    )
    credential_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    credential_rotation_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_successful_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    authentication_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    capability_status: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=True
    )
    failure_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "owner_tid",
            "owner_oid",
            "provider",
            "scope_id",
            "credential_client_id",
            name="uq_cloud_connection_owner_scope",
        ),
        Index("ix_cloud_connections_owner", "owner_tid", "owner_oid"),
    )


class DatabricksJobSnapshotModel(Base):
    """Durable PostgreSQL snapshot of a discovered Databricks job and its D3/D6 evidence."""

    __tablename__ = "databricks_job_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    job_name: Mapped[str] = mapped_column(String(512), nullable=False)
    cloud: Mapped[str] = mapped_column(String(20), nullable=False, default="aws")
    creator_user_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    schedule_quartz_expression: Mapped[str | None] = mapped_column(String(128), nullable=True)
    schedule_timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    schedule_paused: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    max_concurrent_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    timeout_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    task_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dag_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    workload_category: Mapped[str] = mapped_column(
        String(64), nullable=False, default="other_or_unknown"
    )
    job_complexity: Mapped[str] = mapped_column(
        String(64), nullable=False, default="insufficient_evidence"
    )
    preliminary_classification: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    history_status: Mapped[str] = mapped_column(
        String(64), nullable=False, default="HISTORY_UNAVAILABLE"
    )
    has_more_runs: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    observation_window_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    coverage_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    performance_metrics: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict
    )
    optimization_evidence: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict
    )
    last_ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "job_id",
            name="uq_dbx_job_snapshot_scope",
        ),
        Index("ix_dbx_job_snapshot_conn_ws", "connection_id", "workspace_id"),
    )


class DatabricksJobTaskModel(Base):
    """Durable task definition and dependency DAG edges for a Databricks job."""

    __tablename__ = "databricks_job_tasks"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    job_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    task_key: Mapped[str] = mapped_column(String(256), nullable=False)
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    depends_on: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    target_reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_status: Mapped[str] = mapped_column(
        String(64), nullable=False, default="SOURCE_UNAVAILABLE"
    )
    compute_type: Mapped[str] = mapped_column(String(64), nullable=False, default="UNKNOWN")
    spot_policy: Mapped[str] = mapped_column(String(64), nullable=False, default="UNKNOWN")
    cluster_mode: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cluster_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    new_cluster_node_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    new_cluster_num_workers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timeout_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_retries: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "job_id",
            "task_key",
            name="uq_dbx_job_task_scope",
        ),
        Index("ix_dbx_job_tasks_job", "connection_id", "workspace_id", "job_id"),
    )


class DatabricksJobRunModel(Base):
    """Durable historical job run and child task run telemetry."""

    __tablename__ = "databricks_job_runs"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    job_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    run_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    run_type: Mapped[str] = mapped_column(String(64), nullable=False, default="JOB_RUN")
    creator_user_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    state: Mapped[str] = mapped_column(String(64), nullable=False)
    result_state: Mapped[str | None] = mapped_column(String(64), nullable=True)
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    run_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    execution_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    setup_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cleanup_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    task_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tasks_succeeded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tasks_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sanitized_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    task_runs_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "job_id",
            "run_id",
            name="uq_dbx_job_run_scope",
        ),
        Index("ix_dbx_job_runs_job", "connection_id", "workspace_id", "job_id"),
    )


class DatabricksIngestionCheckpointModel(Base):
    """Checkpoints for Databricks Job & Source Intelligence ingestion."""

    __tablename__ = "databricks_ingestion_checkpoints"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    domain: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    records_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    observation_window: Mapped[str | None] = mapped_column(String(128), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_refreshed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "domain",
            name="uq_dbx_ingestion_checkpoint_scope",
        ),
    )


class DatabricksSourceRecordModel(Base):
    """Durable metadata, provenance, hash, dependencies, and complexity for a job-associated source."""

    __tablename__ = "databricks_source_records"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    task_key: Mapped[str] = mapped_column(String(256), nullable=False)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    original_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    workspace_object_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    git_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    git_branch: Mapped[str | None] = mapped_column(String(128), nullable=True)
    git_commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_revision: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sha256_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_modified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    accessibility_status: Mapped[str] = mapped_column(String(64), nullable=False)
    association_evidence: Mapped[str] = mapped_column(Text, nullable=False)
    historical_revision_available: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    is_standalone_sample: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    analyzer_version: Mapped[str] = mapped_column(String(32), nullable=False, default="d4-v1")
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    complexity_metrics: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict
    )
    dependencies: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    finding_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "job_id",
            "task_key",
            name="uq_dbx_source_record_scope",
        ),
        Index("ix_dbx_source_record_ws_job", "connection_id", "workspace_id", "job_id"),
    )


class DatabricksSourceFindingModel(Base):
    """Durable static analysis finding linked to a DatabricksSourceRecordModel."""

    __tablename__ = "databricks_source_findings"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    finding_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    job_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    task_key: Mapped[str] = mapped_column(String(256), nullable=False)
    source_object_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    language: Mapped[str] = mapped_column(String(32), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    finding_category: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    source_location: Mapped[str] = mapped_column(String(128), nullable=False)
    sanitized_evidence: Mapped[str] = mapped_column(Text, nullable=False)
    observed_pattern: Mapped[str] = mapped_column(Text, nullable=False)
    potential_impact: Mapped[str] = mapped_column(Text, nullable=False)
    proposed_improvement: Mapped[str] = mapped_column(Text, nullable=False)
    applicability_conditions: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence_rationale: Mapped[str] = mapped_column(Text, nullable=False)
    missing_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    estimated_effort: Mapped[str | None] = mapped_column(String(32), nullable=True)
    validation_approach: Mapped[str] = mapped_column(Text, nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "finding_id",
            name="uq_dbx_source_finding_scope",
        ),
        Index("ix_dbx_source_findings_job", "connection_id", "workspace_id", "job_id"),
    )


class DatabricksComputeSnapshotModel(Base):
    """Durable compute configuration snapshot (configured or historical run compute)."""

    __tablename__ = "databricks_compute_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    snapshot_key: Mapped[str] = mapped_column(String(256), nullable=False)
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    job_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    task_key: Mapped[str | None] = mapped_column(String(256), nullable=True)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cluster_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    compute_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    compute_type: Mapped[str] = mapped_column(String(64), nullable=False)
    runtime_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    driver_node_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    worker_node_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fixed_worker_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    autoscale_min_workers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    autoscale_max_workers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cloud_provider: Mapped[str] = mapped_column(String(20), nullable=False, default="aws")
    region: Mapped[str | None] = mapped_column(String(64), nullable=True)
    availability_zone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    spot_policy: Mapped[str] = mapped_column(String(64), nullable=False, default="UNKNOWN")
    on_demand_fallback: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    auto_termination_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    photon_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    performance_target: Mapped[str | None] = mapped_column(String(64), nullable=True)
    instance_pool_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    compute_policy_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_historical_run_compute: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "snapshot_key",
            name="uq_dbx_compute_snapshot_scope",
        ),
    )


class DatabricksComputeUtilizationModel(Base):
    """Durable node utilization observations or explicit unavailability records."""

    __tablename__ = "databricks_compute_utilization"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    obs_key: Mapped[str] = mapped_column(String(256), nullable=False)
    cluster_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observation_window: Mapped[str] = mapped_column(String(128), nullable=False)
    telemetry_status: Mapped[str] = mapped_column(String(64), nullable=False)
    status_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    freshness_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "obs_key",
            name="uq_dbx_compute_util_scope",
        ),
    )


class DatabricksDbuUsageRecordModel(Base):
    """Authorized Databricks DBU usage records (ORIGINAL, RETRACTION, RESTATEMENT)."""

    __tablename__ = "databricks_dbu_usage_records"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    account_id: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    usage_record_id: Mapped[str] = mapped_column(String(128), nullable=False)
    sku_name: Mapped[str] = mapped_column(String(128), nullable=False)
    usage_unit: Mapped[str] = mapped_column(String(32), nullable=False, default="DBU")
    usage_quantity: Mapped[Decimal] = mapped_column(Numeric(24, 10), nullable=False)
    usage_start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    usage_end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    cloud_provider: Mapped[str] = mapped_column(String(20), nullable=False, default="aws")
    billing_origin: Mapped[str | None] = mapped_column(String(64), nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cluster_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    warehouse_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    record_type: Mapped[str] = mapped_column(String(32), nullable=False, default="ORIGINAL")
    correction_of_record_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "usage_record_id",
            "record_type",
            name="uq_dbx_dbu_usage_scope",
        ),
    )


class DatabricksSkuPricingModel(Base):
    """Time-effective Databricks SKU catalog pricing."""

    __tablename__ = "databricks_sku_pricing_records"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    cloud_provider: Mapped[str] = mapped_column(String(20), nullable=False)
    sku_name: Mapped[str] = mapped_column(String(128), nullable=False)
    usage_unit: Mapped[str] = mapped_column(String(32), nullable=False, default="DBU")
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="USD")
    list_price_usd: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    effective_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "cloud_provider",
            "sku_name",
            "usage_unit",
            "currency",
            "effective_start",
            name="uq_dbx_sku_pricing_effective",
        ),
    )


class DatabricksCostAttributionModel(Base):
    """Persisted job/task/run cost attribution and reconciliation records."""

    __tablename__ = "databricks_cost_attributions"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    attribution_key: Mapped[str] = mapped_column(String(256), nullable=False)
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    job_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    task_key: Mapped[str | None] = mapped_column(String(256), nullable=True)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sku_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    attribution_priority: Mapped[str] = mapped_column(String(64), nullable=False)
    cost_status: Mapped[str] = mapped_column(String(32), nullable=False)
    dbu_quantity: Mapped[Decimal | None] = mapped_column(Numeric(24, 10), nullable=True)
    catalog_estimated_cost_usd: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 6), nullable=True
    )
    invoiced_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    cloud_infra_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    shared_allocated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    unattributed_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="USD")
    methodology: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[str] = mapped_column(String(32), nullable=False)
    limitations: Mapped[str | None] = mapped_column(Text, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "attribution_key",
            name="uq_dbx_cost_attribution_scope",
        ),
    )


class DatabricksComplexityAssessmentModel(Base):
    """Persisted Phase D6 job complexity scoring assessment."""

    __tablename__ = "databricks_complexity_assessments"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    job_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    job_name: Mapped[str] = mapped_column(String(512), nullable=False)
    complexity_level: Mapped[str] = mapped_column(String(32), nullable=False)
    total_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_possible_score: Mapped[int] = mapped_column(Integer, nullable=False)
    scoring_version: Mapped[str] = mapped_column(String(64), nullable=False)
    is_preliminary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    preliminary_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_completeness: Mapped[float] = mapped_column(Float, nullable=False)
    dimensions_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    missing_signals_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    assessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "job_id",
            name="uq_dbx_complexity_scope",
        ),
    )


class DatabricksOptimizationRecommendationModel(Base):
    """Persisted Phase D6 deterministic and AI-enriched Databricks recommendations."""

    __tablename__ = "databricks_optimization_recommendations"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    recommendation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    priority: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    job_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    complexity_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    evidence_summary: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_references_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    affected_tasks_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    affected_clusters_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    affected_paths_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    problem_statement: Mapped[str] = mapped_column(Text, nullable=False)
    proposed_change: Mapped[str] = mapped_column(Text, nullable=False)
    implementation_steps_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    code_comparison_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    estimated_monthly_savings_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    savings_basis: Mapped[str] = mapped_column(Text, nullable=False)
    estimated_runtime_change: Mapped[str | None] = mapped_column(String(256), nullable=True)
    assumptions_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    risks_and_tradeoffs_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    implementation_effort: Mapped[str] = mapped_column(String(32), nullable=False)
    requires_human_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    validation_steps_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    rollback_plan: Mapped[str] = mapped_column(Text, nullable=False)
    analysis_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rule_version: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_version: Mapped[str] = mapped_column(String(64), nullable=False)
    cache_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "recommendation_id",
            name="uq_dbx_opt_recommendation_scope",
        ),
    )


class DatabricksAiInvocationRecordModel(Base):
    """Audit log of Databricks AI enrichment invocations and approval metadata."""

    __tablename__ = "databricks_ai_invocation_records"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    invocation_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    analysis_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    cache_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    human_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approval_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DatabricksOptimizationRunModel(Base):
    """Generation history and cache index for Phase D6 optimization runs."""

    __tablename__ = "databricks_optimization_runs"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    run_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    analysis_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(64), nullable=False)
    scoring_version: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_version: Mapped[str] = mapped_column(String(64), nullable=False)
    source_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    recommendation_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    standalone_samples_excluded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    limitations_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class NotificationDeviceSubscriptionModel(Base):
    """Persisted Web Push device subscription scoped to authenticated tenant and user."""

    __tablename__ = "notification_device_subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    user_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    device_label: Mapped[str] = mapped_column(String(128), nullable=False, default="Browser Device")
    browser_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    os_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    endpoint_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    encrypted_keys: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_push_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_push_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("owner_key", "endpoint_hash", name="uq_notif_sub_owner_endpoint"),
    )


class NotificationEventModel(Base):
    """PostgreSQL notification outbox & persisted alert history."""

    __tablename__ = "notification_events"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    user_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    cloud_provider: Mapped[str] = mapped_column(String(32), nullable=False, default="multi_cloud")
    connection_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    workspace_or_resource_ref: Mapped[str | None] = mapped_column(String(256), nullable=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False, default="info")
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    internal_destination: Mapped[str] = mapped_column(String(512), nullable=False, default="/")
    dedup_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    outbox_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", index=True
    )
    deliver_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    event_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class NotificationDeliveryAttemptModel(Base):
    """Audit trail of each Web Push delivery attempt per subscription."""

    __tablename__ = "notification_delivery_attempts"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    event_id: Mapped[uuid.UUID] = mapped_column(GUID, nullable=False, index=True)
    subscription_id: Mapped[uuid.UUID] = mapped_column(GUID, nullable=False, index=True)
    attempt_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    push_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_classification: Mapped[str | None] = mapped_column(String(128), nullable=True)


class NotificationPreferenceModel(Base):
    """Per-user desktop & mobile notification preferences."""

    __tablename__ = "notification_preferences"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    desktop_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    mobile_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    enabled_categories_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    minimum_severity: Mapped[str] = mapped_column(String(32), nullable=False, default="info")
    quiet_hours_start: Mapped[str | None] = mapped_column(String(16), nullable=True)
    quiet_hours_end: Mapped[str | None] = mapped_column(String(16), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


# ---------------------------------------------------------------------------
# Phase D9: Multi-Cloud Workload Permission Intelligence & Access Requests
# ---------------------------------------------------------------------------


class WorkloadPermissionFindingModel(Base):
    """Per-capability read-only permission inspection finding for a workload."""

    __tablename__ = "workload_permission_findings"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    owner_key: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    workspace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    workload_id: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    capability: Mapped[str] = mapped_column(String(64), nullable=False)
    availability_status: Mapped[str] = mapped_column(String(64), nullable=False)
    required_permission: Mapped[str] = mapped_column(String(256), nullable=False)
    provider_permission_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    resource_scope: Mapped[str] = mapped_column(String(512), nullable=False)
    identity_requiring_access: Mapped[str] = mapped_column(String(256), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    supporting_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    recommended_corrective_action: Mapped[str] = mapped_column(Text, nullable=False)
    last_checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class WorkloadOwnerMappingModel(Base):
    """Authoritative owner / approver resolution record for a workload."""

    __tablename__ = "workload_owner_mappings"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    owner_key: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    workspace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    workload_id: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    job_creator: Mapped[str | None] = mapped_column(String(256), nullable=True)
    job_owner: Mapped[str | None] = mapped_column(String(256), nullable=True)
    runtime_identity: Mapped[str | None] = mapped_column(String(256), nullable=True)
    resource_owner: Mapped[str | None] = mapped_column(String(256), nullable=True)
    source_code_owner: Mapped[str | None] = mapped_column(String(256), nullable=True)
    access_approver_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    access_approver_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    resolution_source: Mapped[str] = mapped_column(String(128), nullable=False)
    confidence: Mapped[str] = mapped_column(String(32), nullable=False, default="unresolved")
    evidence: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class AccessRequestModel(Base):
    """Durable enterprise access request lifecycle record."""

    __tablename__ = "access_requests"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    request_code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    owner_key: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    account_or_subscription_id: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    workspace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    workspace_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    workload_id: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    workload_name: Mapped[str] = mapped_column(String(256), nullable=False)
    workload_type: Mapped[str] = mapped_column(String(128), nullable=False, default="workload")
    requester_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    requester_name: Mapped[str] = mapped_column(String(256), nullable=False)
    requester_email: Mapped[str] = mapped_column(String(320), nullable=False)
    sender_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    sender_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    identity_requiring_access: Mapped[str] = mapped_column(String(256), nullable=False)
    approver_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    approver_email: Mapped[str | None] = mapped_column(String(320), nullable=True, index=True)
    resource_scope: Mapped[str] = mapped_column(String(512), nullable=False)
    business_justification: Mapped[str] = mapped_column(Text, nullable=False)
    requested_duration_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    email_delivery_status: Mapped[str] = mapped_column(
        String(64), nullable=False, default="NOT_SENT"
    )
    verification_status: Mapped[str] = mapped_column(
        String(64), nullable=False, default="NOT_VERIFIED"
    )
    approval_comments: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    reminder_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_reminder_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    email_submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class AccessRequestItemModel(Base):
    """Individual permission item inside a consolidated access request."""

    __tablename__ = "access_request_items"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("access_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    capability: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_permission: Mapped[str] = mapped_column(String(256), nullable=False)
    provider_permission_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    resource_scope: Mapped[str] = mapped_column(String(512), nullable=False)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verification_status: Mapped[str] = mapped_column(String(64), nullable=False, default="PENDING")
    grant_instructions_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)


class AccessRequestEventModel(Base):
    """Immutable chronological audit timeline event for an access request."""

    __tablename__ = "access_request_events"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("access_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_name: Mapped[str] = mapped_column(String(256), nullable=False)
    actor_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    outcome: Mapped[str] = mapped_column(String(64), nullable=False)
    details: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AccessRequestEmailOutboxModel(Base):
    """Persistent outbox for outgoing access request & reminder emails."""

    __tablename__ = "access_request_email_outbox"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("access_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    sender_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    recipient_email: Mapped[str] = mapped_column(String(320), nullable=False)
    subject: Mapped[str] = mapped_column(String(512), nullable=False)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    body_html: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="mock")
    delivery_status: Mapped[str] = mapped_column(String(64), nullable=False, default="QUEUED")
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AccessRequestDeliveryAttemptModel(Base):
    """Individual email delivery attempt log."""

    __tablename__ = "access_request_delivery_attempts"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    outbox_id: Mapped[uuid.UUID] = mapped_column(
        GUID,
        ForeignKey("access_request_email_outbox.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    error_classification: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AccessRequestApprovalRecordModel(Base):
    """Formal approval/rejection/clarification record by an authorized reviewer."""

    __tablename__ = "access_request_approval_records"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("access_requests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    decision: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # approved | rejected | info_requested
    reviewer_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reviewer_name: Mapped[str] = mapped_column(String(256), nullable=False)
    reviewer_email: Mapped[str] = mapped_column(String(320), nullable=False)
    comments: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class MicrosoftAccountConnectionModel(Base):
    """Per-user delegated Microsoft 365 account connection for Graph Mail.Send (Phase D9.3)."""

    __tablename__ = "microsoft_account_connections"
    __table_args__ = (UniqueConstraint("owner_key", name="uq_ms_account_conn_owner"),)

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    owner_key: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    finops_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    finops_tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    ms_oid: Mapped[str] = mapped_column(String(128), nullable=False)
    ms_tid: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str] = mapped_column(String(256), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    organization: Mapped[str | None] = mapped_column(String(256), nullable=True)
    scopes_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    mail_send_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    connection_status: Mapped[str] = mapped_column(String(32), nullable=False, default="connected")
    encryption_kid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    encrypted_access_token: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    encrypted_refresh_token: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_connected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_refreshed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class MicrosoftOAuthStateModel(Base):
    """Single-use OAuth2 state + PKCE + nonce store binding login to FinOps user."""

    __tablename__ = "microsoft_oauth_states"

    state: Mapped[str] = mapped_column(String(128), primary_key=True)
    nonce: Mapped[str] = mapped_column(String(128), nullable=False)
    code_verifier: Mapped[str] = mapped_column(String(256), nullable=False)
    owner_key: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    finops_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    finops_tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    return_to: Mapped[str] = mapped_column(String(512), nullable=False)
    pending_request_context_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsObservabilityMetricPointModel(Base):
    """Idempotent persisted AWS CloudWatch network/observability metric datapoint (Phase D9.6.2A)."""

    __tablename__ = "aws_observability_metric_points"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "resource_id",
            "namespace",
            "metric_name",
            "dimensions_hash",
            "bucket_timestamp",
            "statistic",
            name="uq_aws_obs_metric_point",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    region: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_id: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    namespace: Mapped[str] = mapped_column(String(128), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(128), nullable=False)
    dimensions_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    dimensions_json: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    bucket_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    statistic: Mapped[str] = mapped_column(String(32), nullable=False)
    unit: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_source: Mapped[str] = mapped_column(
        String(64), nullable=False, default="aws_cloudwatch_sdk"
    )
    collection_status: Mapped[str] = mapped_column(String(64), nullable=False, default="LIVE")
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsCloudTrailEventModel(Base):
    """Deduplicated AWS CloudTrail management event record (Phase D9.6.2A)."""

    __tablename__ = "aws_cloudtrail_events"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "event_id",
            name="uq_aws_cloudtrail_event_dedup",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(64), nullable=False)
    region: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_name: Mapped[str] = mapped_column(String(256), nullable=False)
    event_source: Mapped[str] = mapped_column(String(256), nullable=False)
    event_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    read_only: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    actor: Mapped[str | None] = mapped_column(String(256), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    resources_json: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False, default=list)
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsDatabaseResourceModel(Base):
    """Normalized AWS database & Redshift Serverless resource metadata (Phase D9.6.2B)."""

    __tablename__ = "aws_database_resources"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "service",
            "resource_type",
            "resource_id",
            name="uq_aws_db_resource",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    region: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    service: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(48), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(256), nullable=False)
    resource_name: Mapped[str] = mapped_column(String(256), nullable=False)
    resource_arn: Mapped[str | None] = mapped_column(String(512), nullable=True)
    parent_resource_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    status: Mapped[str] = mapped_column(String(48), nullable=False)
    discovery_status: Mapped[str] = mapped_column(String(48), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    tags_json: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False, default=list)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsDatabaseRecoveryPointModel(Base):
    """Normalized AWS database recovery point and snapshot metadata (Phase D9.6.2B)."""

    __tablename__ = "aws_database_recovery_points"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "service",
            "item_type",
            "item_id",
            name="uq_aws_db_recovery_point",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    region: Mapped[str] = mapped_column(String(32), nullable=False)
    service: Mapped[str] = mapped_column(String(48), nullable=False)
    namespace_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    item_type: Mapped[str] = mapped_column(String(32), nullable=False)
    item_id: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str | None] = mapped_column(String(48), nullable=True)
    created_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_size_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsGlueJobModel(Base):
    """Normalized AWS Glue job metadata with strict argument redaction (Phase D9.6.2C)."""

    __tablename__ = "aws_glue_jobs"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "job_name",
            name="uq_aws_glue_job",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    region: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    job_name: Mapped[str] = mapped_column(String(256), nullable=False)
    command_name: Mapped[str] = mapped_column(String(64), nullable=False)
    glue_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    worker_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    number_of_workers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_capacity: Mapped[float | None] = mapped_column(Float, nullable=True)
    role_arn: Mapped[str | None] = mapped_column(String(512), nullable=True)
    role_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    role_status: Mapped[str] = mapped_column(String(48), nullable=False)
    safe_arguments_json: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    sensitive_arg_keys_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    tags_json: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsGlueJobRunModel(Base):
    """Normalized AWS Glue job run metadata (Phase D9.6.2C)."""

    __tablename__ = "aws_glue_job_runs"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "job_name",
            "run_id",
            name="uq_aws_glue_job_run",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    region: Mapped[str] = mapped_column(String(32), nullable=False)
    job_name: Mapped[str] = mapped_column(String(256), nullable=False)
    run_id: Mapped[str] = mapped_column(String(256), nullable=False)
    job_run_state: Mapped[str] = mapped_column(String(48), nullable=False)
    started_on: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_on: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    execution_time_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    worker_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    number_of_workers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dpu_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    attempt: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message_redacted: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsGlueWorkflowModel(Base):
    """Normalized AWS Glue workflow DAG & broken dependency metadata (Phase D9.6.2C)."""

    __tablename__ = "aws_glue_workflows"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "workflow_name",
            name="uq_aws_glue_workflow",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    region: Mapped[str] = mapped_column(String(32), nullable=False)
    workflow_name: Mapped[str] = mapped_column(String(256), nullable=False)
    nodes_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    edges_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    broken_dependencies_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    last_run_status: Mapped[str | None] = mapped_column(String(48), nullable=True)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsLambdaFunctionModel(Base):
    """Normalized AWS Lambda metadata (strictly allowlisted, zero env vars/code; Phase D9.6.2D)."""

    __tablename__ = "aws_lambda_functions"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "function_name",
            name="uq_aws_lambda_fn",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    region: Mapped[str] = mapped_column(String(32), nullable=False)
    function_name: Mapped[str] = mapped_column(String(256), nullable=False)
    function_arn: Mapped[str | None] = mapped_column(String(512), nullable=True)
    runtime: Mapped[str | None] = mapped_column(String(64), nullable=True)
    memory_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timeout_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    architectures_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    last_modified: Mapped[str | None] = mapped_column(String(64), nullable=True)
    role_arn: Mapped[str | None] = mapped_column(String(512), nullable=True)
    role_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    role_status: Mapped[str] = mapped_column(String(48), nullable=False)
    logging_config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    cfn_stack_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    runtime_lifecycle_status: Mapped[str] = mapped_column(String(48), nullable=False)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsS3BucketModel(Base):
    """Normalized AWS S3 bucket metadata without object content inspection (Phase D9.6.2D)."""

    __tablename__ = "aws_s3_buckets"
    __table_args__ = (
        UniqueConstraint("owner_key", "connection_id", "bucket_name", name="uq_aws_s3_bucket"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    bucket_name: Mapped[str] = mapped_column(String(256), nullable=False)
    bucket_region: Mapped[str | None] = mapped_column(String(32), nullable=True)
    creation_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    versioning_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    encryption_algorithm: Mapped[str | None] = mapped_column(String(64), nullable=True)
    public_access_block_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    lifecycle_rules_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    storage_bytes: Mapped[float | None] = mapped_column(Float, nullable=True)
    object_count: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsHistoricalResourceSignalModel(Base):
    """Deduplicated historical metric-only & log-group lifecycle signals (Phase D9.6.2D)."""

    __tablename__ = "aws_historical_resource_signals"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "service",
            "resource_id",
            name="uq_aws_hist_signal",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    region: Mapped[str] = mapped_column(String(32), nullable=False)
    service: Mapped[str] = mapped_column(String(48), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(256), nullable=False)
    lifecycle_classification: Mapped[str] = mapped_column(String(64), nullable=False)
    descriptor_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsBedrockInvocationRecordModel(Base):
    """Deduplicated Bedrock invocation operational metadata (ZERO prompts/responses; Phase T1)."""

    __tablename__ = "aws_bedrock_invocation_records"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "request_id",
            name="uq_aws_bedrock_inv_dedup",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    region: Mapped[str] = mapped_column(String(32), nullable=False)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    model_id: Mapped[str] = mapped_column(String(256), nullable=False)
    operation: Mapped[str | None] = mapped_column(String(64), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_read_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_write_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    pricing_status: Mapped[str] = mapped_column(String(32), nullable=False)
    attribution_json: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsAiBillingSnapshotModel(Base):
    """Persisted AWS AI historical billing snapshot from Cost Explorer (Phase T1.1)."""

    __tablename__ = "aws_ai_billing_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "billing_period_start",
            "billing_period_end",
            "service_name",
            "usage_type",
            "region",
            name="uq_aws_ai_bill_snap",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    billing_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    billing_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    service_name: Mapped[str] = mapped_column(String(128), nullable=False)
    usage_type: Mapped[str] = mapped_column(String(256), nullable=False)
    model_alias: Mapped[str | None] = mapped_column(String(128), nullable=True)
    region: Mapped[str] = mapped_column(String(32), nullable=False)
    unit: Mapped[str] = mapped_column(String(64), nullable=False)
    usage_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    normalized_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unblended_cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    blended_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    is_estimated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cost_category: Mapped[str] = mapped_column(String(48), nullable=False)
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Phase T1.3A additive provenance (nullable: legacy rows predate these columns).
    source_granularity: Mapped[str | None] = mapped_column(String(16), nullable=True)
    billing_source: Mapped[str | None] = mapped_column(String(48), nullable=True)
    sync_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    query_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    query_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_complete: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    raw_unblended_cost: Mapped[str | None] = mapped_column(String(64), nullable=True)
    raw_usage_quantity: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AwsAiRecommendationSetModel(Base):
    """Validated AWS AI token-optimization recommendation set (Phase T1.3D).

    The unique key doubles as the cache key: owner, connection, evidence period, evidence
    fingerprint, generation source, model and prompt version. Staleness is derived on read by
    comparing ``evidence_fingerprint`` with the fingerprint of the current evidence.
    """

    __tablename__ = "aws_ai_recommendation_sets"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "evidence_period_start",
            "evidence_period_end",
            "evidence_fingerprint",
            "generation_source",
            "model",
            "prompt_version",
            name="uq_aws_ai_rec_set",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    evidence_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    evidence_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    evidence_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    generation_source: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(96), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(48), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    recommendations_json: Mapped[list[dict[str, object]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    rejected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejection_reasons_json: Mapped[list[str]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    financial_assumptions_json: Mapped[list[str]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    calculation_provenance: Mapped[str] = mapped_column(Text, nullable=False, default="")
    usage_json: Mapped[dict[str, object] | None] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsAiBillingQueryPeriodModel(Base):
    """Ledger of provider periods actually queried (including those that returned no AI billing rows).

    Lets the application tell "queried, provider returned no AI billing" apart from "never queried".
    """

    __tablename__ = "aws_ai_billing_query_periods"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "granularity",
            "period_start",
            "period_end",
            name="uq_aws_ai_bill_query_period",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    granularity: Mapped[str] = mapped_column(String(16), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    rows_returned: Mapped[int] = mapped_column(Integer, nullable=False)
    is_estimated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sync_run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsAiMetricQueryModel(Base):
    """Ledger of approved CloudWatch GetMetricData windows (so empty results persist as 'queried, no datapoints')."""

    __tablename__ = "aws_ai_metric_queries"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "namespace",
            "window_start",
            "window_end",
            "period_seconds",
            name="uq_aws_ai_metric_query",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    region: Mapped[str] = mapped_column(String(32), nullable=False)
    namespace: Mapped[str] = mapped_column(String(48), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    datapoint_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    evidence: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    sync_run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AwsAiMetricDatapointModel(Base):
    """Actual CloudWatch datapoints retrieved under approval (never synthesized)."""

    __tablename__ = "aws_ai_metric_datapoints"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "namespace",
            "metric_name",
            "statistic",
            "period_seconds",
            "ts",
            name="uq_aws_ai_metric_datapoint",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    region: Mapped[str] = mapped_column(String(32), nullable=False)
    namespace: Mapped[str] = mapped_column(String(48), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(64), nullable=False)
    statistic: Mapped[str] = mapped_column(String(16), nullable=False)
    period_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(24, 6), nullable=False)
    sync_run_id: Mapped[str] = mapped_column(String(64), nullable=False)


class AzureBillingSnapshotModel(Base):
    """Idempotent Azure subscription billing snapshot (CSV import or Cost Management Query API 2026-06-01)."""

    __tablename__ = "azure_billing_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "subscription_id",
            "billing_period_start",
            "billing_period_end",
            "granularity",
            "record_type",
            name="uq_azure_billing_snapshot_period",
        ),
        Index("ix_azure_billing_sub_month", "subscription_id", "billing_month"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(24), nullable=False, default="azure")
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    subscription_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    billing_period_start: Mapped[str] = mapped_column(String(16), nullable=False)
    billing_period_end: Mapped[str] = mapped_column(String(16), nullable=False)
    billing_month: Mapped[str] = mapped_column(String(7), nullable=False)
    granularity: Mapped[str] = mapped_column(String(16), nullable=False, default="Monthly")
    record_type: Mapped[str] = mapped_column(String(16), nullable=False, default="actual")
    actual_cost: Mapped[Decimal | None] = mapped_column(Numeric(24, 14), nullable=True)
    forecast_cost: Mapped[Decimal | None] = mapped_column(Numeric(24, 14), nullable=True)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    is_partial_period: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_filename: Mapped[str] = mapped_column(
        String(255), nullable=False, default="cost-analysis.csv"
    )
    source_checksum: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    import_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    data_source: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Historical CSV Snapshot"
    )
    availability_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="accessible"
    )


class AzureBillingSyncStateModel(Base):
    """Tracks Azure Cost Management API sync status without overwriting valid historical snapshots."""

    __tablename__ = "azure_billing_sync_states"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "subscription_id",
            name="uq_azure_billing_sync_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    subscription_id: Mapped[str] = mapped_column(String(64), nullable=False)
    api_version: Mapped[str] = mapped_column(String(24), nullable=False, default="2026-06-01")
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_successful_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_status: Mapped[str] = mapped_column(String(32), nullable=False, default="never_synced")
    last_http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_after_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AzureTokenTelemetryModel(Base):
    """Idempotent Azure Token Economics store (Azure Monitor telemetry & Cost Details billed tokens)."""

    __tablename__ = "azure_token_telemetry"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "subscription_id",
            "resource_id",
            "meter_id",
            "deployment_name",
            "period_start",
            "period_end",
            "granularity",
            "data_source",
            name="uq_azure_token_telemetry_key",
        ),
        Index("ix_azure_token_sub_date", "subscription_id", "usage_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    subscription_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_id: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    resource_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    model_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    deployment_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    meter_id: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    meter_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    unit_of_measure: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    period_start: Mapped[str] = mapped_column(String(32), nullable=False)
    period_end: Mapped[str] = mapped_column(String(32), nullable=False)
    usage_date: Mapped[str] = mapped_column(String(16), nullable=False)
    granularity: Mapped[str] = mapped_column(String(16), nullable=False, default="Daily")
    classification: Mapped[str] = mapped_column(
        String(48), nullable=False, default="billed_token_quantities"
    )
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cached_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    billed_quantity: Mapped[Decimal | None] = mapped_column(Numeric(24, 6), nullable=True)
    expenditure: Mapped[Decimal | None] = mapped_column(Numeric(24, 12), nullable=True)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    data_source: Mapped[str] = mapped_column(String(64), nullable=False, default="Cost Details CSV")
    source_checksum: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    import_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AzureProviderBillingServiceModel(Base):
    """Idempotent Azure Cost Management Summary+Data export rows (service/meter-subcategory monthly actuals)."""

    __tablename__ = "azure_provider_billing_services"
    __table_args__ = (
        UniqueConstraint(
            "owner_key",
            "connection_id",
            "subscription_id",
            "usage_date",
            "service_family",
            "service_name",
            "meter_category",
            "meter_subcategory",
            "charge_type",
            name="uq_azure_prov_billing_svc_row",
        ),
        Index("ix_azure_prov_svc_sub_date", "subscription_id", "usage_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    subscription_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    scope_type: Mapped[str] = mapped_column(String(32), nullable=False, default="Subscription")
    usage_date: Mapped[str] = mapped_column(String(16), nullable=False)
    billing_month: Mapped[str] = mapped_column(String(7), nullable=False)
    publisher_type: Mapped[str] = mapped_column(String(64), nullable=False, default="Microsoft")
    charge_type: Mapped[str] = mapped_column(String(32), nullable=False, default="Usage")
    service_family: Mapped[str] = mapped_column(String(120), nullable=False)
    service_name: Mapped[str] = mapped_column(String(120), nullable=False)
    meter_category: Mapped[str] = mapped_column(String(120), nullable=False)
    meter_subcategory: Mapped[str] = mapped_column(String(160), nullable=False)
    actual_cost: Mapped[Decimal] = mapped_column(Numeric(24, 15), nullable=False)
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    data_source: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Historical Provider Billing"
    )
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    source_checksum: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    import_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AppUserModel(Base):
    """Application user account with Argon2id password hash (D1)."""

    __tablename__ = "app_users"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(200), nullable=True, unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False, default="FinOps User")
    organization: Mapped[str] = mapped_column(String(80), nullable=False, default="bizmetric")
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    roles: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False, default=lambda: ["FinOpsAdmin"]
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    must_rotate_password: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AppUserSessionModel(Base):
    """Persistent PostgreSQL HTTP-only session with CSRF token and expiry (D1)."""

    __tablename__ = "app_user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    session_token_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    csrf_token: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(GUID, nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_key: Mapped[str] = mapped_column(String(140), nullable=False, index=True)
    remember_me: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FinopsIngestionJobModel(Base):
    """Persistent leased job queue for FinOps background ingestion (F05, F21)."""

    __tablename__ = "finops_ingestion_jobs"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", index=True
    )
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    stream: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="QUEUED", index=True)
    requested_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    claimed_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    next_run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    budget_limit_units: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    budget_used_units: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FinopsIngestionBatchModel(Base):
    """Ingestion batch staging & manifest tracking (F06, F24)."""

    __tablename__ = "finops_ingestion_batches"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(GUID, nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    stream: Mapped[str] = mapped_column(String(64), nullable=False)
    cursor_token: Mapped[str | None] = mapped_column(String(256), nullable=True)
    expected_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    received_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    record_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="STAGED")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FinopsResourceHistoryModel(Base):
    """SCD Type-2 non-overlapping resource version history and safe deletion tracking (F07, F20)."""

    __tablename__ = "finops_resource_history"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    account_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    region: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    native_resource_id: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state: Mapped[str] = mapped_column(String(64), nullable=False, default="UNKNOWN")
    deletion_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ACTIVE", index=True
    )
    last_complete_scan_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False, default=dict
    )


class FinopsAlertEventModel(Base):
    """Alert lifecycle table with deduplication, acknowledgement, resolution, and cooldown (F27)."""

    __tablename__ = "finops_alert_events"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", index=True
    )
    dedup_key: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(24), nullable=False, default="MEDIUM")
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN", index=True)
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FinopsDailyCostRollupModel(Base):
    """Incremental daily financial rollup table for fast dashboard KPIs (Phase 05.8b)."""

    __tablename__ = "finops_daily_cost_rollups"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", index=True
    )
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    usage_date: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    cloud: Mapped[str] = mapped_column(String(32), nullable=False)
    sku_name: Mapped[str] = mapped_column(String(200), nullable=False)
    billing_origin_product: Mapped[str | None] = mapped_column(String(100), nullable=True)
    usage_unit: Mapped[str] = mapped_column(String(50), nullable=False)
    record_type: Mapped[str] = mapped_column(String(32), nullable=False, default="ORIGINAL")
    cost_basis: Mapped[str] = mapped_column(String(64), nullable=False)
    match_status: Mapped[str] = mapped_column(String(32), nullable=False)
    pricing_matched: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    total_usage_quantity: Mapped[Decimal] = mapped_column(
        Numeric(38, 18), nullable=False, default=Decimal("0")
    )
    total_effective_cost: Mapped[Decimal | None] = mapped_column(Numeric(38, 18), nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_finops_rollups_tenant_ws_date", "tenant_id", "workspace_id", "usage_date"),
    )


class CustomerRefreshSettingsModel(Base):
    """Per-customer refresh policy and publication version (Phase 05.8-G / G.1)."""

    __tablename__ = "customer_refresh_settings"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(
        String(128), nullable=False, unique=True, default="default", index=True
    )
    auto_refresh_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    default_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    cost_billing_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    token_telemetry_interval_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=300
    )
    dbu_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    inventory_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=3600)
    metrics_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    optimization_interval_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3600
    )
    refresh_on_login: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    refresh_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ACTIVE_SESSION_ONLY"
    )
    heartbeat_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    presence_timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    hidden_grace_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    provider_overrides_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict
    )
    connection_overrides_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict
    )
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    data_publication_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )


class FinopsRefreshHistoryModel(Base):
    """Synchronization execution history across scheduled and manual triggers (Phase 05.8-G)."""

    __tablename__ = "finops_refresh_history"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="default", index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    connection_id: Mapped[str] = mapped_column(String(128), nullable=False, default="default")
    data_source: Mapped[str] = mapped_column(String(64), nullable=False)
    trigger_type: Mapped[str] = mapped_column(String(32), nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    records_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicates_excluded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="COMPLETED")
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CustomerActiveSessionModel(Base):
    """Server-validated active user presence lease per tenant (Phase 05.8-G.1)."""

    __tablename__ = "customer_active_sessions"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False, default="anonymous")
    visibility_state: Mapped[str] = mapped_column(String(24), nullable=False, default="visible")
    last_heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_visible_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
