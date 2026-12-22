"""Architecture v4 additive schema: tenant RLS, leased job queue, batch staging, resource history, alerts.

Revision ID: 2026_12_16_0025
Revises: 2026_12_14_0024
Create Date: 2026-12-16 17:45:00
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2026_12_16_0025"
down_revision = "2026_12_14_0024"
branch_labels = None
depends_on = None

_RLS_TABLES = (
    "billing_usage_records",
    "billing_price_records",
    "databricks_ingestion_checkpoints",
    "databricks_job_snapshots",
    "databricks_compute_snapshots",
    "databricks_ai_invocation_records",
    "databricks_optimization_recommendations",
    "finops_ingestion_jobs",
    "finops_ingestion_batches",
    "finops_resource_history",
    "finops_alert_events",
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # 1. Additive columns on billing_usage_records & billing_price_records (F02, F03, F04, F14)
    usage_cols = {c["name"] for c in inspector.get_columns("billing_usage_records")}
    if "tenant_id" not in usage_cols:
        op.add_column(
            "billing_usage_records",
            sa.Column("tenant_id", sa.String(128), nullable=False, server_default="default"),
        )
        op.create_index(
            "ix_billing_usage_records_tenant_id", "billing_usage_records", ["tenant_id"]
        )
    if "source_namespace" not in usage_cols:
        op.add_column(
            "billing_usage_records",
            sa.Column("source_namespace", sa.String(64), nullable=True),
        )
    if "record_version" not in usage_cols:
        op.add_column(
            "billing_usage_records",
            sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        )
    if "charge_ownership_key" not in usage_cols:
        op.add_column(
            "billing_usage_records",
            sa.Column("charge_ownership_key", sa.String(256), nullable=True),
        )
        op.create_index(
            "ix_billing_usage_records_charge_ownership_key",
            "billing_usage_records",
            ["charge_ownership_key"],
        )

    price_cols = {c["name"] for c in inspector.get_columns("billing_price_records")}
    if "tenant_id" not in price_cols:
        op.add_column(
            "billing_price_records",
            sa.Column("tenant_id", sa.String(128), nullable=False, server_default="default"),
        )
        op.create_index(
            "ix_billing_price_records_tenant_id", "billing_price_records", ["tenant_id"]
        )

    # 2. Persistent leased job queue (F05, F21)
    if not inspector.has_table("finops_ingestion_jobs"):
        op.create_table(
            "finops_ingestion_jobs",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.String(128), nullable=False, server_default="default"),
            sa.Column("connection_id", sa.String(128), nullable=False),
            sa.Column("workspace_id", sa.String(128), nullable=False),
            sa.Column("stream", sa.String(64), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="QUEUED"),
            sa.Column("requested_generation", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("claimed_generation", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("lease_owner", sa.String(128), nullable=True),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
            sa.Column(
                "next_run_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column("budget_limit_units", sa.Integer(), nullable=False, server_default="100"),
            sa.Column("budget_used_units", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_error_code", sa.String(64), nullable=True),
            sa.Column("last_error_message", sa.Text(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "tenant_id",
                "connection_id",
                "workspace_id",
                "stream",
                name="uq_finops_ingestion_jobs_scope_stream",
            ),
        )
        op.create_index(
            "ix_finops_ingestion_jobs_tenant_id", "finops_ingestion_jobs", ["tenant_id"]
        )
        op.create_index("ix_finops_ingestion_jobs_status", "finops_ingestion_jobs", ["status"])

    # 3. Ingestion batch staging & manifest (F06, F24)
    if not inspector.has_table("finops_ingestion_batches"):
        op.create_table(
            "finops_ingestion_batches",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.String(128), nullable=False, server_default="default"),
            sa.Column("job_id", sa.Uuid(), nullable=False),
            sa.Column("connection_id", sa.String(128), nullable=False),
            sa.Column("workspace_id", sa.String(128), nullable=False),
            sa.Column("stream", sa.String(64), nullable=False),
            sa.Column("cursor_token", sa.String(256), nullable=True),
            sa.Column("expected_pages", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("received_pages", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("record_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("checksum", sa.String(64), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="STAGED"),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_finops_ingestion_batches_tenant_id", "finops_ingestion_batches", ["tenant_id"]
        )
        op.create_index(
            "ix_finops_ingestion_batches_job_id", "finops_ingestion_batches", ["job_id"]
        )

    # 4. SCD Type-2 Resource History (F07, F20)
    if not inspector.has_table("finops_resource_history"):
        op.create_table(
            "finops_resource_history",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.String(128), nullable=False, server_default="default"),
            sa.Column("provider", sa.String(32), nullable=False),
            sa.Column("account_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("region", sa.String(64), nullable=False, server_default=""),
            sa.Column("workspace_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("native_resource_id", sa.String(256), nullable=False),
            sa.Column("resource_type", sa.String(64), nullable=False),
            sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
            sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
            sa.Column("state", sa.String(64), nullable=False, server_default="UNKNOWN"),
            sa.Column("deletion_status", sa.String(32), nullable=False, server_default="ACTIVE"),
            sa.Column("last_complete_scan_id", sa.String(128), nullable=True),
            sa.Column(
                "metadata_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_finops_resource_history_tenant_id", "finops_resource_history", ["tenant_id"]
        )
        op.create_index(
            "ix_finops_resource_history_native_id",
            "finops_resource_history",
            ["native_resource_id"],
        )

    # 5. Alert Lifecycle Events (F27)
    if not inspector.has_table("finops_alert_events"):
        op.create_table(
            "finops_alert_events",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.String(128), nullable=False, server_default="default"),
            sa.Column("dedup_key", sa.String(256), nullable=False),
            sa.Column("workspace_id", sa.String(128), nullable=False),
            sa.Column("severity", sa.String(24), nullable=False, server_default="MEDIUM"),
            sa.Column("category", sa.String(64), nullable=False),
            sa.Column("title", sa.String(256), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="OPEN"),
            sa.Column("cooldown_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("acknowledged_by", sa.String(128), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_finops_alert_events_tenant_id", "finops_alert_events", ["tenant_id"])
        op.create_index("ix_finops_alert_events_dedup_key", "finops_alert_events", ["dedup_key"])

    # 6. PostgreSQL Row-Level Security (F04)
    if bind.dialect.name == "postgresql":
        for tbl in _RLS_TABLES:
            if inspector.has_table(tbl):
                op.execute(sa.text(f'ALTER TABLE "{tbl}" ENABLE ROW LEVEL SECURITY'))
                op.execute(sa.text(f'ALTER TABLE "{tbl}" FORCE ROW LEVEL SECURITY'))
                op.execute(sa.text(f'DROP POLICY IF EXISTS tenant_isolation_policy ON "{tbl}"'))
                op.execute(
                    sa.text(
                        f'CREATE POLICY tenant_isolation_policy ON "{tbl}" '
                        "USING (tenant_id = COALESCE(NULLIF(current_setting('app.current_tenant_id', true), ''), 'default')) "
                        "WITH CHECK (tenant_id = COALESCE(NULLIF(current_setting('app.current_tenant_id', true), ''), 'default'))"
                    )
                )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if bind.dialect.name == "postgresql":
        for tbl in _RLS_TABLES:
            if inspector.has_table(tbl):
                op.execute(sa.text(f'DROP POLICY IF EXISTS tenant_isolation_policy ON "{tbl}"'))
                op.execute(sa.text(f'ALTER TABLE "{tbl}" NO FORCE ROW LEVEL SECURITY'))
                op.execute(sa.text(f'ALTER TABLE "{tbl}" DISABLE ROW LEVEL SECURITY'))
    for tbl in (
        "finops_alert_events",
        "finops_resource_history",
        "finops_ingestion_batches",
        "finops_ingestion_jobs",
    ):
        if inspector.has_table(tbl):
            op.drop_table(tbl)
