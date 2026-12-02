"""Databricks Compute and Cost Intelligence tables (Phase D5).

Revision ID: 2026_12_01_0007
Revises: 2026_12_01_0006
Create Date: 2026-12-01 12:35:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "2026_12_01_0007"
down_revision: str | None = "2026_12_01_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "databricks_compute_snapshots",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("connection_id", sa.String(128), nullable=False),
        sa.Column("workspace_id", sa.String(64), nullable=False),
        sa.Column("snapshot_key", sa.String(256), nullable=False),
        sa.Column("job_id", sa.String(64), nullable=True),
        sa.Column("job_name", sa.String(512), nullable=True),
        sa.Column("task_key", sa.String(256), nullable=True),
        sa.Column("run_id", sa.String(64), nullable=True),
        sa.Column("cluster_id", sa.String(128), nullable=True),
        sa.Column("compute_name", sa.String(256), nullable=True),
        sa.Column("compute_type", sa.String(64), nullable=False),
        sa.Column("runtime_version", sa.String(128), nullable=True),
        sa.Column("driver_node_type", sa.String(64), nullable=True),
        sa.Column("worker_node_type", sa.String(64), nullable=True),
        sa.Column("fixed_worker_count", sa.Integer(), nullable=True),
        sa.Column("autoscale_min_workers", sa.Integer(), nullable=True),
        sa.Column("autoscale_max_workers", sa.Integer(), nullable=True),
        sa.Column("cloud_provider", sa.String(20), nullable=False, server_default="aws"),
        sa.Column("region", sa.String(64), nullable=True),
        sa.Column("availability_zone", sa.String(64), nullable=True),
        sa.Column("spot_policy", sa.String(64), nullable=False, server_default="UNKNOWN"),
        sa.Column("on_demand_fallback", sa.Boolean(), nullable=True),
        sa.Column("auto_termination_minutes", sa.Integer(), nullable=True),
        sa.Column("photon_enabled", sa.Boolean(), nullable=True),
        sa.Column("performance_target", sa.String(64), nullable=True),
        sa.Column("instance_pool_id", sa.String(128), nullable=True),
        sa.Column("compute_policy_id", sa.String(128), nullable=True),
        sa.Column(
            "is_historical_run_compute",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "observed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "snapshot_key",
            name="uq_dbx_compute_snapshot_scope",
        ),
    )

    op.create_table(
        "databricks_compute_utilization",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("connection_id", sa.String(128), nullable=False),
        sa.Column("workspace_id", sa.String(64), nullable=False),
        sa.Column("obs_key", sa.String(256), nullable=False),
        sa.Column("cluster_id", sa.String(128), nullable=True),
        sa.Column("job_id", sa.String(64), nullable=True),
        sa.Column("run_id", sa.String(64), nullable=True),
        sa.Column("observation_window", sa.String(128), nullable=False),
        sa.Column("telemetry_status", sa.String(64), nullable=False),
        sa.Column("status_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "metrics_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("freshness_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "obs_key",
            name="uq_dbx_compute_util_scope",
        ),
    )

    op.create_table(
        "databricks_dbu_usage_records",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("connection_id", sa.String(128), nullable=False),
        sa.Column("account_id", sa.String(128), nullable=False),
        sa.Column("workspace_id", sa.String(64), nullable=False),
        sa.Column("usage_record_id", sa.String(128), nullable=False),
        sa.Column("sku_name", sa.String(128), nullable=False),
        sa.Column("usage_unit", sa.String(32), nullable=False, server_default="DBU"),
        sa.Column("usage_quantity", sa.Numeric(24, 10), nullable=False),
        sa.Column("usage_start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("usage_end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cloud_provider", sa.String(20), nullable=False, server_default="aws"),
        sa.Column("billing_origin", sa.String(64), nullable=True),
        sa.Column("job_id", sa.String(64), nullable=True),
        sa.Column("run_id", sa.String(64), nullable=True),
        sa.Column("cluster_id", sa.String(128), nullable=True),
        sa.Column("warehouse_id", sa.String(128), nullable=True),
        sa.Column("record_type", sa.String(32), nullable=False, server_default="ORIGINAL"),
        sa.Column("correction_of_record_id", sa.String(128), nullable=True),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "usage_record_id",
            "record_type",
            name="uq_dbx_dbu_usage_scope",
        ),
    )

    op.create_table(
        "databricks_sku_pricing_records",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("cloud_provider", sa.String(20), nullable=False),
        sa.Column("sku_name", sa.String(128), nullable=False),
        sa.Column("usage_unit", sa.String(32), nullable=False, server_default="DBU"),
        sa.Column("currency", sa.String(16), nullable=False, server_default="USD"),
        sa.Column("list_price_usd", sa.Numeric(18, 6), nullable=False),
        sa.Column("effective_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_end", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "cloud_provider",
            "sku_name",
            "usage_unit",
            "currency",
            "effective_start",
            name="uq_dbx_sku_pricing_effective",
        ),
    )

    op.create_table(
        "databricks_cost_attributions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("connection_id", sa.String(128), nullable=False),
        sa.Column("workspace_id", sa.String(64), nullable=False),
        sa.Column("attribution_key", sa.String(256), nullable=False),
        sa.Column("job_id", sa.String(64), nullable=True),
        sa.Column("job_name", sa.String(512), nullable=True),
        sa.Column("task_key", sa.String(256), nullable=True),
        sa.Column("run_id", sa.String(64), nullable=True),
        sa.Column("sku_name", sa.String(128), nullable=True),
        sa.Column("attribution_priority", sa.String(64), nullable=False),
        sa.Column("cost_status", sa.String(32), nullable=False),
        sa.Column("dbu_quantity", sa.Numeric(24, 10), nullable=True),
        sa.Column("catalog_estimated_cost_usd", sa.Numeric(18, 6), nullable=True),
        sa.Column("invoiced_cost_usd", sa.Numeric(18, 6), nullable=True),
        sa.Column("cloud_infra_cost_usd", sa.Numeric(18, 6), nullable=True),
        sa.Column("shared_allocated_cost_usd", sa.Numeric(18, 6), nullable=True),
        sa.Column("unattributed_cost_usd", sa.Numeric(18, 6), nullable=True),
        sa.Column("currency", sa.String(16), nullable=False, default="USD"),
        sa.Column("methodology", sa.Text(), nullable=False),
        sa.Column("confidence", sa.String(32), nullable=False),
        sa.Column("limitations", sa.Text(), nullable=True),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "connection_id",
            "workspace_id",
            "attribution_key",
            name="uq_dbx_cost_attribution_scope",
        ),
    )


def downgrade() -> None:
    op.drop_table("databricks_cost_attributions")
    op.drop_table("databricks_sku_pricing_records")
    op.drop_table("databricks_dbu_usage_records")
    op.drop_table("databricks_compute_utilization")
    op.drop_table("databricks_compute_snapshots")
