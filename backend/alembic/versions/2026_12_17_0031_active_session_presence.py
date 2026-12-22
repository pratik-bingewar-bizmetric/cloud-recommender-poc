"""Phase 05.8-G.1: Active-session presence tracking & ACTIVE_SESSION_ONLY refresh mode.

Revision ID: 2026_12_17_0031
Revises: 2026_12_17_0030
Create Date: 2026-12-17
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2026_12_17_0031"
down_revision = "2026_12_17_0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "customer_refresh_settings",
        sa.Column(
            "refresh_mode",
            sa.String(length=32),
            nullable=False,
            server_default="ACTIVE_SESSION_ONLY",
        ),
    )
    op.add_column(
        "customer_refresh_settings",
        sa.Column("heartbeat_interval_seconds", sa.Integer(), nullable=False, server_default="30"),
    )
    op.add_column(
        "customer_refresh_settings",
        sa.Column("presence_timeout_seconds", sa.Integer(), nullable=False, server_default="90"),
    )
    op.add_column(
        "customer_refresh_settings",
        sa.Column("hidden_grace_seconds", sa.Integer(), nullable=False, server_default="90"),
    )

    op.create_table(
        "customer_active_sessions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("session_id", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False, server_default="anonymous"),
        sa.Column(
            "visibility_state", sa.String(length=24), nullable=False, server_default="visible"
        ),
        sa.Column(
            "last_heartbeat_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "last_visible_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "tenant_id", "session_id", name="uq_customer_active_session_tenant_sid"
        ),
    )
    op.create_index(
        "ix_customer_active_sessions_tenant_expires",
        "customer_active_sessions",
        ["tenant_id", "expires_at"],
    )

    # PostgreSQL Row-Level Security & finops_app_runtime grants
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE customer_active_sessions TO finops_app_runtime;
            END IF;
        END
        $$;
        """
    )
    op.execute("ALTER TABLE customer_active_sessions ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE customer_active_sessions FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY tenant_isolation_policy ON customer_active_sessions
            USING (
                COALESCE(current_setting('app.current_tenant_id', true), '') <> ''
                AND tenant_id = current_setting('app.current_tenant_id', true)
            )
            WITH CHECK (
                COALESCE(current_setting('app.current_tenant_id', true), '') <> ''
                AND tenant_id = current_setting('app.current_tenant_id', true)
            );
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation_policy ON customer_active_sessions;")
    op.drop_index(
        "ix_customer_active_sessions_tenant_expires", table_name="customer_active_sessions"
    )
    op.drop_table("customer_active_sessions")
    op.drop_column("customer_refresh_settings", "hidden_grace_seconds")
    op.drop_column("customer_refresh_settings", "presence_timeout_seconds")
    op.drop_column("customer_refresh_settings", "heartbeat_interval_seconds")
    op.drop_column("customer_refresh_settings", "refresh_mode")
