"""Customer configurable refresh settings and synchronization history (Phase 05.8-G).

Revision ID: 2026_12_17_0030
Revises: 2026_12_17_0029
Create Date: 2026-12-17 15:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2026_12_17_0030"
down_revision = "2026_12_17_0029"
branch_labels = None
depends_on = None

_FAIL_CLOSED_POLICY_EXPR = (
    "CASE "
    "WHEN current_setting('app.require_tenant_context', true) = 'on' THEN "
    "NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL "
    "AND tenant_id = current_setting('app.current_tenant_id', true) "
    "ELSE "
    "tenant_id = COALESCE(NULLIF(current_setting('app.current_tenant_id', true), ''), 'default') "
    "END"
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    json_type: sa.types.TypeEngine[object] = (
        postgresql.JSONB(astext_type=sa.Text()) if bind.dialect.name == "postgresql" else sa.JSON()
    )
    id_type: sa.types.TypeEngine[object] = (
        postgresql.UUID(as_uuid=True) if bind.dialect.name == "postgresql" else sa.String(36)
    )

    if not inspector.has_table("customer_refresh_settings"):
        op.create_table(
            "customer_refresh_settings",
            sa.Column("id", id_type, primary_key=True),
            sa.Column("tenant_id", sa.String(128), nullable=False, server_default="default"),
            sa.Column(
                "auto_refresh_enabled", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column(
                "default_interval_seconds", sa.Integer(), nullable=False, server_default="300"
            ),
            sa.Column(
                "cost_billing_interval_seconds", sa.Integer(), nullable=False, server_default="300"
            ),
            sa.Column(
                "token_telemetry_interval_seconds",
                sa.Integer(),
                nullable=False,
                server_default="300",
            ),
            sa.Column("dbu_interval_seconds", sa.Integer(), nullable=False, server_default="300"),
            sa.Column(
                "inventory_interval_seconds", sa.Integer(), nullable=False, server_default="3600"
            ),
            sa.Column(
                "metrics_interval_seconds", sa.Integer(), nullable=False, server_default="300"
            ),
            sa.Column(
                "optimization_interval_seconds", sa.Integer(), nullable=False, server_default="3600"
            ),
            sa.Column("refresh_on_login", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column(
                "provider_overrides_json",
                json_type,
                nullable=False,
                server_default=sa.text("'{}'")
                if bind.dialect.name != "postgresql"
                else sa.text("'{}'::jsonb"),
            ),
            sa.Column(
                "connection_overrides_json",
                json_type,
                nullable=False,
                server_default=sa.text("'{}'")
                if bind.dialect.name != "postgresql"
                else sa.text("'{}'::jsonb"),
            ),
            sa.Column("paused_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("data_publication_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )
        op.create_index(
            "uq_customer_refresh_settings_tenant",
            "customer_refresh_settings",
            ["tenant_id"],
            unique=True,
        )

    if not inspector.has_table("finops_refresh_history"):
        op.create_table(
            "finops_refresh_history",
            sa.Column("id", id_type, primary_key=True),
            sa.Column("tenant_id", sa.String(128), nullable=False, server_default="default"),
            sa.Column("provider", sa.String(32), nullable=False, server_default="unknown"),
            sa.Column("connection_id", sa.String(128), nullable=False, server_default="default"),
            sa.Column("data_source", sa.String(64), nullable=False),
            sa.Column("trigger_type", sa.String(32), nullable=False),
            sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "started_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("duration_ms", sa.Integer(), nullable=True),
            sa.Column("records_fetched", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("records_inserted", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("records_updated", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("duplicates_excluded", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("status", sa.String(32), nullable=False, server_default="COMPLETED"),
            sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )
        op.create_index(
            "ix_finops_refresh_hist_tenant_created",
            "finops_refresh_history",
            ["tenant_id", "created_at"],
        )

    if bind.dialect.name == "postgresql":
        for tbl in ("customer_refresh_settings", "finops_refresh_history"):
            op.execute(sa.text(f'ALTER TABLE "{tbl}" ENABLE ROW LEVEL SECURITY'))
            op.execute(sa.text(f'ALTER TABLE "{tbl}" FORCE ROW LEVEL SECURITY'))
            op.execute(sa.text(f'DROP POLICY IF EXISTS tenant_isolation_policy ON "{tbl}"'))
            op.execute(
                sa.text(
                    f'CREATE POLICY tenant_isolation_policy ON "{tbl}" '
                    f"USING ({_FAIL_CLOSED_POLICY_EXPR}) "
                    f"WITH CHECK ({_FAIL_CLOSED_POLICY_EXPR})"
                )
            )
            op.execute(
                sa.text(
                    f"""
                    DO $$
                    BEGIN
                        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') THEN
                            GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE "{tbl}" TO finops_app_runtime;
                        END IF;
                    EXCEPTION WHEN insufficient_privilege THEN
                        NULL;
                    END $$;
                    """
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for tbl in ("finops_refresh_history", "customer_refresh_settings"):
        if inspector.has_table(tbl):
            op.drop_table(tbl)
