"""Add Phase N1 Web Push notification tables.

Revision ID: 2026_12_02_0009
Revises: 2026_12_01_0008
Create Date: 2026-12-02 10:40:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "2026_12_02_0009"
down_revision = "2026_12_01_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification_device_subscriptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("owner_key", sa.String(length=200), nullable=False),
        sa.Column("device_label", sa.String(length=128), nullable=False),
        sa.Column("browser_name", sa.String(length=64), nullable=True),
        sa.Column("os_name", sa.String(length=64), nullable=True),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("endpoint_hash", sa.String(length=64), nullable=False),
        sa.Column("encrypted_keys", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("failure_count", sa.Integer(), nullable=False),
        sa.Column("last_push_status_code", sa.Integer(), nullable=True),
        sa.Column("last_push_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_key", "endpoint_hash", name="uq_notif_sub_owner_endpoint"),
    )
    op.create_index(
        "ix_notification_device_subscriptions_user_id",
        "notification_device_subscriptions",
        ["user_id"],
    )
    op.create_index(
        "ix_notification_device_subscriptions_owner_key",
        "notification_device_subscriptions",
        ["owner_key"],
    )

    op.create_table(
        "notification_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("owner_key", sa.String(length=200), nullable=False),
        sa.Column("cloud_provider", sa.String(length=32), nullable=False),
        sa.Column("connection_id", sa.String(length=128), nullable=True),
        sa.Column("workspace_or_resource_ref", sa.String(length=256), nullable=True),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("internal_destination", sa.String(length=512), nullable=False),
        sa.Column("dedup_key", sa.String(length=128), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        sa.Column("outbox_status", sa.String(length=32), nullable=False),
        sa.Column(
            "deliver_after",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "event_timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notification_events_user_id", "notification_events", ["user_id"])
    op.create_index("ix_notification_events_owner_key", "notification_events", ["owner_key"])
    op.create_index("ix_notification_events_dedup_key", "notification_events", ["dedup_key"])
    op.create_index(
        "ix_notification_events_outbox_status", "notification_events", ["outbox_status"]
    )
    op.create_index(
        "ix_notification_events_deliver_after", "notification_events", ["deliver_after"]
    )

    op.create_table(
        "notification_delivery_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("subscription_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "attempt_timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("push_status_code", sa.Integer(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("error_classification", sa.String(length=128), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_notification_delivery_attempts_event_id",
        "notification_delivery_attempts",
        ["event_id"],
    )
    op.create_index(
        "ix_notification_delivery_attempts_subscription_id",
        "notification_delivery_attempts",
        ["subscription_id"],
    )

    op.create_table(
        "notification_preferences",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("owner_key", sa.String(length=200), nullable=False),
        sa.Column("desktop_enabled", sa.Boolean(), nullable=False),
        sa.Column("mobile_enabled", sa.Boolean(), nullable=False),
        sa.Column("enabled_categories_json", sa.JSON(), nullable=False),
        sa.Column("minimum_severity", sa.String(length=32), nullable=False),
        sa.Column("quiet_hours_start", sa.String(length=16), nullable=True),
        sa.Column("quiet_hours_end", sa.String(length=16), nullable=True),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_key", name="uq_notif_pref_owner"),
    )


def downgrade() -> None:
    op.drop_table("notification_preferences")
    op.drop_index(
        "ix_notification_delivery_attempts_subscription_id",
        table_name="notification_delivery_attempts",
    )
    op.drop_index(
        "ix_notification_delivery_attempts_event_id",
        table_name="notification_delivery_attempts",
    )
    op.drop_table("notification_delivery_attempts")
    op.drop_index("ix_notification_events_deliver_after", table_name="notification_events")
    op.drop_index("ix_notification_events_outbox_status", table_name="notification_events")
    op.drop_index("ix_notification_events_dedup_key", table_name="notification_events")
    op.drop_index("ix_notification_events_owner_key", table_name="notification_events")
    op.drop_index("ix_notification_events_user_id", table_name="notification_events")
    op.drop_table("notification_events")
    op.drop_index(
        "ix_notification_device_subscriptions_owner_key",
        table_name="notification_device_subscriptions",
    )
    op.drop_index(
        "ix_notification_device_subscriptions_user_id",
        table_name="notification_device_subscriptions",
    )
    op.drop_table("notification_device_subscriptions")

