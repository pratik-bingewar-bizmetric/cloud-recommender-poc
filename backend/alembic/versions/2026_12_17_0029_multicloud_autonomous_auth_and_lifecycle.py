"""Autonomous multicloud authentication, capability registry, and lifecycle audit (Phase 05.8-D).

Revision ID: 2026_12_17_0029
Revises: 2026_12_16_0028
Create Date: 2026-12-17 12:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2026_12_17_0029"
down_revision = "2026_12_16_0028"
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

    existing_cols = {c["name"] for c in inspector.get_columns("cloud_connections")}
    add_cols: list[sa.Column[object]] = [
        sa.Column("external_id", sa.String(128), nullable=True),
        sa.Column("role_arn", sa.String(256), nullable=True),
        sa.Column("selected_scopes", json_type, nullable=True),
        sa.Column("selected_regions", json_type, nullable=True),
        sa.Column("credential_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("credential_rotation_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_successful_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("authentication_status", sa.String(32), nullable=True),
        sa.Column("capability_status", json_type, nullable=True),
        sa.Column("failure_category", sa.String(64), nullable=True),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    ]
    for col in add_cols:
        if col.name not in existing_cols:
            op.add_column("cloud_connections", col)

    if not inspector.has_table("cloud_connection_capabilities"):
        op.create_table(
            "cloud_connection_capabilities",
            sa.Column("id", id_type, primary_key=True),
            sa.Column("tenant_id", sa.String(128), nullable=False, server_default="default"),
            sa.Column("connection_id", sa.String(128), nullable=False),
            sa.Column("provider", sa.String(32), nullable=False),
            sa.Column("capability_key", sa.String(64), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="NOT_TESTED"),
            sa.Column("detail_message", sa.Text(), nullable=True),
            sa.Column(
                "checked_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )
        op.create_index(
            "ix_cloud_conn_cap_tenant_conn",
            "cloud_connection_capabilities",
            ["tenant_id", "connection_id"],
        )
        op.create_index(
            "uq_cloud_conn_cap_key",
            "cloud_connection_capabilities",
            ["tenant_id", "connection_id", "capability_key"],
            unique=True,
        )

    if not inspector.has_table("cloud_connection_audit_events"):
        op.create_table(
            "cloud_connection_audit_events",
            sa.Column("id", id_type, primary_key=True),
            sa.Column("tenant_id", sa.String(128), nullable=False, server_default="default"),
            sa.Column("connection_id", sa.String(128), nullable=False),
            sa.Column("actor_id", sa.String(128), nullable=False),
            sa.Column("event_type", sa.String(64), nullable=False),
            sa.Column("outcome", sa.String(32), nullable=False),
            sa.Column("metadata_json", json_type, nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )
        op.create_index(
            "ix_cloud_conn_audit_tenant_conn",
            "cloud_connection_audit_events",
            ["tenant_id", "connection_id", "created_at"],
        )

    if bind.dialect.name == "postgresql":
        for tbl in ("cloud_connection_capabilities", "cloud_connection_audit_events"):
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
    for tbl in ("cloud_connection_audit_events", "cloud_connection_capabilities"):
        if inspector.has_table(tbl):
            op.drop_table(tbl)
    existing_cols = {c["name"] for c in inspector.get_columns("cloud_connections")}
    for col_name in (
        "archived_at",
        "disabled_at",
        "failure_category",
        "capability_status",
        "authentication_status",
        "last_successful_sync_at",
        "credential_rotation_at",
        "credential_version",
        "selected_regions",
        "selected_scopes",
        "role_arn",
        "external_id",
    ):
        if col_name in existing_cols:
            op.drop_column("cloud_connections", col_name)
