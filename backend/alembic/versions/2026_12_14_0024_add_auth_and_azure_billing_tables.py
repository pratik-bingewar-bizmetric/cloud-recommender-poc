"""Add auth and Azure billing/token tables missing from earlier Alembic history.

Revision ID: 2026_12_14_0024
Revises: 2026_12_09_0023
Create Date: 2026-12-14 12:30:00
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2026_12_14_0024"
down_revision = "2026_12_09_0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("azure_billing_snapshots"):
        op.create_table(
            "azure_billing_snapshots",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("owner_key", sa.String(140), nullable=False),
            sa.Column("provider", sa.String(24), nullable=False, server_default="azure"),
            sa.Column("connection_id", sa.String(64), nullable=False),
            sa.Column("subscription_id", sa.String(64), nullable=False),
            sa.Column("billing_period_start", sa.String(16), nullable=False),
            sa.Column("billing_period_end", sa.String(16), nullable=False),
            sa.Column("billing_month", sa.String(7), nullable=False),
            sa.Column("granularity", sa.String(16), nullable=False, server_default="Monthly"),
            sa.Column("record_type", sa.String(16), nullable=False, server_default="actual"),
            sa.Column("actual_cost", sa.Numeric(24, 14), nullable=True),
            sa.Column("forecast_cost", sa.Numeric(24, 14), nullable=True),
            sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
            sa.Column("is_partial_period", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column(
                "source_filename",
                sa.String(255),
                nullable=False,
                server_default="cost-analysis.csv",
            ),
            sa.Column("source_checksum", sa.String(64), nullable=False, server_default=""),
            sa.Column("import_timestamp", sa.DateTime(timezone=True), nullable=False),
            sa.Column(
                "data_source",
                sa.String(64),
                nullable=False,
                server_default="Historical CSV Snapshot",
            ),
            sa.Column(
                "availability_status", sa.String(24), nullable=False, server_default="accessible"
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "owner_key",
                "connection_id",
                "subscription_id",
                "billing_period_start",
                "billing_period_end",
                "granularity",
                "record_type",
                name="uq_azure_billing_snapshot_period",
            ),
        )
        op.create_index(
            "ix_azure_billing_snapshots_owner_key", "azure_billing_snapshots", ["owner_key"]
        )
        op.create_index(
            "ix_azure_billing_snapshots_connection_id", "azure_billing_snapshots", ["connection_id"]
        )
        op.create_index(
            "ix_azure_billing_snapshots_subscription_id",
            "azure_billing_snapshots",
            ["subscription_id"],
        )
        op.create_index(
            "ix_azure_billing_sub_month",
            "azure_billing_snapshots",
            ["subscription_id", "billing_month"],
        )

    if not inspector.has_table("azure_billing_sync_states"):
        op.create_table(
            "azure_billing_sync_states",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("owner_key", sa.String(140), nullable=False),
            sa.Column("connection_id", sa.String(64), nullable=False),
            sa.Column("subscription_id", sa.String(64), nullable=False),
            sa.Column("api_version", sa.String(24), nullable=False, server_default="2026-06-01"),
            sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_successful_sync_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_status", sa.String(32), nullable=False, server_default="never_synced"),
            sa.Column("last_http_status", sa.Integer(), nullable=True),
            sa.Column("last_error_message", sa.Text(), nullable=True),
            sa.Column("retry_after_seconds", sa.Integer(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "owner_key",
                "connection_id",
                "subscription_id",
                name="uq_azure_billing_sync_scope",
            ),
        )
        op.create_index(
            "ix_azure_billing_sync_states_owner_key", "azure_billing_sync_states", ["owner_key"]
        )

    if not inspector.has_table("azure_token_telemetry"):
        op.create_table(
            "azure_token_telemetry",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("owner_key", sa.String(140), nullable=False),
            sa.Column("connection_id", sa.String(64), nullable=False),
            sa.Column("subscription_id", sa.String(64), nullable=False),
            sa.Column("resource_id", sa.String(512), nullable=False, server_default=""),
            sa.Column("resource_name", sa.String(200), nullable=False, server_default=""),
            sa.Column("model_name", sa.String(120), nullable=False, server_default=""),
            sa.Column("deployment_name", sa.String(120), nullable=False, server_default=""),
            sa.Column("meter_id", sa.String(120), nullable=False, server_default=""),
            sa.Column("meter_name", sa.String(200), nullable=False, server_default=""),
            sa.Column("unit_of_measure", sa.String(64), nullable=False, server_default=""),
            sa.Column("period_start", sa.String(32), nullable=False),
            sa.Column("period_end", sa.String(32), nullable=False),
            sa.Column("usage_date", sa.String(16), nullable=False),
            sa.Column("granularity", sa.String(16), nullable=False, server_default="Daily"),
            sa.Column(
                "classification",
                sa.String(48),
                nullable=False,
                server_default="billed_token_quantities",
            ),
            sa.Column("input_tokens", sa.Integer(), nullable=True),
            sa.Column("output_tokens", sa.Integer(), nullable=True),
            sa.Column("cached_tokens", sa.Integer(), nullable=True),
            sa.Column("total_tokens", sa.Integer(), nullable=True),
            sa.Column("billed_quantity", sa.Numeric(24, 6), nullable=True),
            sa.Column("expenditure", sa.Numeric(24, 12), nullable=True),
            sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
            sa.Column(
                "data_source", sa.String(64), nullable=False, server_default="Cost Details CSV"
            ),
            sa.Column("source_checksum", sa.String(64), nullable=False, server_default=""),
            sa.Column("import_timestamp", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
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
        )
        op.create_index(
            "ix_azure_token_telemetry_owner_key", "azure_token_telemetry", ["owner_key"]
        )
        op.create_index(
            "ix_azure_token_telemetry_connection_id", "azure_token_telemetry", ["connection_id"]
        )
        op.create_index(
            "ix_azure_token_telemetry_subscription_id", "azure_token_telemetry", ["subscription_id"]
        )
        op.create_index(
            "ix_azure_token_sub_date", "azure_token_telemetry", ["subscription_id", "usage_date"]
        )

    if not inspector.has_table("azure_provider_billing_services"):
        op.create_table(
            "azure_provider_billing_services",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("owner_key", sa.String(140), nullable=False),
            sa.Column("connection_id", sa.String(64), nullable=False),
            sa.Column("subscription_id", sa.String(64), nullable=False),
            sa.Column("scope_type", sa.String(32), nullable=False, server_default="Subscription"),
            sa.Column("usage_date", sa.String(16), nullable=False),
            sa.Column("billing_month", sa.String(7), nullable=False),
            sa.Column("publisher_type", sa.String(64), nullable=False, server_default="Microsoft"),
            sa.Column("charge_type", sa.String(32), nullable=False, server_default="Usage"),
            sa.Column("service_family", sa.String(120), nullable=False),
            sa.Column("service_name", sa.String(120), nullable=False),
            sa.Column("meter_category", sa.String(120), nullable=False),
            sa.Column("meter_subcategory", sa.String(160), nullable=False),
            sa.Column("actual_cost", sa.Numeric(24, 15), nullable=False),
            sa.Column("currency", sa.String(12), nullable=False, server_default="USD"),
            sa.Column(
                "data_source",
                sa.String(64),
                nullable=False,
                server_default="Historical Provider Billing",
            ),
            sa.Column("source_filename", sa.String(255), nullable=False, server_default=""),
            sa.Column("source_checksum", sa.String(64), nullable=False, server_default=""),
            sa.Column("import_timestamp", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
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
        )
        op.create_index(
            "ix_azure_provider_billing_services_owner_key",
            "azure_provider_billing_services",
            ["owner_key"],
        )
        op.create_index(
            "ix_azure_provider_billing_services_connection_id",
            "azure_provider_billing_services",
            ["connection_id"],
        )
        op.create_index(
            "ix_azure_provider_billing_services_subscription_id",
            "azure_provider_billing_services",
            ["subscription_id"],
        )
        op.create_index(
            "ix_azure_prov_svc_sub_date",
            "azure_provider_billing_services",
            ["subscription_id", "usage_date"],
        )

    if not inspector.has_table("app_users"):
        op.create_table(
            "app_users",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("username", sa.String(120), nullable=False),
            sa.Column("email", sa.String(200), nullable=True),
            sa.Column("display_name", sa.String(160), nullable=False, server_default="FinOps User"),
            sa.Column("organization", sa.String(80), nullable=False, server_default="bizmetric"),
            sa.Column("password_hash", sa.Text(), nullable=False),
            sa.Column(
                "roles",
                sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
                nullable=False,
            ),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column(
                "must_rotate_password", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_app_users_username", "app_users", ["username"], unique=True)
        op.create_index("ix_app_users_email", "app_users", ["email"], unique=True)

    if not inspector.has_table("app_user_sessions"):
        op.create_table(
            "app_user_sessions",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("session_token_hash", sa.String(64), nullable=False),
            sa.Column("csrf_token", sa.String(64), nullable=False),
            sa.Column("user_id", sa.Uuid(), nullable=False),
            sa.Column("username", sa.String(120), nullable=False),
            sa.Column("owner_key", sa.String(140), nullable=False),
            sa.Column("remember_me", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_app_user_sessions_session_token_hash",
            "app_user_sessions",
            ["session_token_hash"],
            unique=True,
        )
        op.create_index("ix_app_user_sessions_user_id", "app_user_sessions", ["user_id"])
        op.create_index("ix_app_user_sessions_owner_key", "app_user_sessions", ["owner_key"])


def downgrade() -> None:
    for tbl in (
        "app_user_sessions",
        "app_users",
        "azure_provider_billing_services",
        "azure_token_telemetry",
        "azure_billing_sync_states",
        "azure_billing_snapshots",
    ):
        op.drop_table(tbl)
