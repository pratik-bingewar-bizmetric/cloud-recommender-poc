"""Add Phase D9 workload permission intelligence and access request management tables.

Revision ID: 2026_12_02_0010
Revises: 2026_12_02_0009
Create Date: 2026-12-02 12:30:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2026_12_02_0010"
down_revision = "2026_12_02_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workload_permission_findings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=200), nullable=False),
        sa.Column("connection_id", sa.String(length=128), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(length=128), nullable=True),
        sa.Column("workload_id", sa.String(length=256), nullable=False),
        sa.Column("capability", sa.String(length=64), nullable=False),
        sa.Column("availability_status", sa.String(length=64), nullable=False),
        sa.Column("required_permission", sa.String(length=256), nullable=False),
        sa.Column("provider_permission_id", sa.String(length=256), nullable=True),
        sa.Column("resource_scope", sa.String(length=512), nullable=False),
        sa.Column("identity_requiring_access", sa.String(length=256), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("supporting_evidence", sa.Text(), nullable=True),
        sa.Column("recommended_corrective_action", sa.Text(), nullable=False),
        sa.Column(
            "last_checked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_workload_permission_findings_owner_key", "workload_permission_findings", ["owner_key"]
    )
    op.create_index(
        "ix_workload_permission_findings_connection_id",
        "workload_permission_findings",
        ["connection_id"],
    )
    op.create_index(
        "ix_workload_permission_findings_workload_id",
        "workload_permission_findings",
        ["workload_id"],
    )

    op.create_table(
        "workload_owner_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=200), nullable=False),
        sa.Column("connection_id", sa.String(length=128), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(length=128), nullable=True),
        sa.Column("workload_id", sa.String(length=256), nullable=False),
        sa.Column("job_creator", sa.String(length=256), nullable=True),
        sa.Column("job_owner", sa.String(length=256), nullable=True),
        sa.Column("runtime_identity", sa.String(length=256), nullable=True),
        sa.Column("resource_owner", sa.String(length=256), nullable=True),
        sa.Column("source_code_owner", sa.String(length=256), nullable=True),
        sa.Column("access_approver_name", sa.String(length=256), nullable=True),
        sa.Column("access_approver_email", sa.String(length=320), nullable=True),
        sa.Column("resolution_source", sa.String(length=128), nullable=False),
        sa.Column("confidence", sa.String(length=32), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_workload_owner_mappings_owner_key", "workload_owner_mappings", ["owner_key"]
    )
    op.create_index(
        "ix_workload_owner_mappings_connection_id", "workload_owner_mappings", ["connection_id"]
    )
    op.create_index(
        "ix_workload_owner_mappings_workload_id", "workload_owner_mappings", ["workload_id"]
    )

    op.create_table(
        "access_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_code", sa.String(length=64), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=200), nullable=False),
        sa.Column("connection_id", sa.String(length=128), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("account_or_subscription_id", sa.String(length=256), nullable=False),
        sa.Column("workspace_id", sa.String(length=128), nullable=True),
        sa.Column("workspace_name", sa.String(length=256), nullable=True),
        sa.Column("workload_id", sa.String(length=256), nullable=False),
        sa.Column("workload_name", sa.String(length=256), nullable=False),
        sa.Column("workload_type", sa.String(length=128), nullable=False),
        sa.Column("requester_user_id", sa.String(length=128), nullable=False),
        sa.Column("requester_name", sa.String(length=256), nullable=False),
        sa.Column("requester_email", sa.String(length=320), nullable=False),
        sa.Column("identity_requiring_access", sa.String(length=256), nullable=False),
        sa.Column("approver_name", sa.String(length=256), nullable=True),
        sa.Column("approver_email", sa.String(length=320), nullable=True),
        sa.Column("resource_scope", sa.String(length=512), nullable=False),
        sa.Column("business_justification", sa.Text(), nullable=False),
        sa.Column("requested_duration_days", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=64), nullable=False),
        sa.Column("email_delivery_status", sa.String(length=64), nullable=False),
        sa.Column("verification_status", sa.String(length=64), nullable=False),
        sa.Column("approval_comments", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("reminder_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_reminder_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("email_submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_code"),
        sa.UniqueConstraint("idempotency_key"),
    )
    op.create_index("ix_access_requests_owner_key", "access_requests", ["owner_key"])
    op.create_index("ix_access_requests_connection_id", "access_requests", ["connection_id"])
    op.create_index("ix_access_requests_workload_id", "access_requests", ["workload_id"])
    op.create_index("ix_access_requests_approver_email", "access_requests", ["approver_email"])
    op.create_index("ix_access_requests_status", "access_requests", ["status"])

    op.create_table(
        "access_request_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("capability", sa.String(length=64), nullable=False),
        sa.Column("requested_permission", sa.String(length=256), nullable=False),
        sa.Column("provider_permission_id", sa.String(length=256), nullable=True),
        sa.Column("resource_scope", sa.String(length=512), nullable=False),
        sa.Column("is_mandatory", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("verification_status", sa.String(length=64), nullable=False),
        sa.Column("grant_instructions_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["request_id"], ["access_requests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_access_request_items_request_id", "access_request_items", ["request_id"])

    op.create_table(
        "access_request_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("actor_name", sa.String(length=256), nullable=False),
        sa.Column("actor_email", sa.String(length=320), nullable=True),
        sa.Column("outcome", sa.String(length=64), nullable=False),
        sa.Column("details", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["request_id"], ["access_requests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_access_request_events_request_id", "access_request_events", ["request_id"])

    op.create_table(
        "access_request_email_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column("recipient_email", sa.String(length=320), nullable=False),
        sa.Column("subject", sa.String(length=512), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("body_html", sa.Text(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("delivery_status", sa.String(length=64), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("provider_message_id", sa.String(length=256), nullable=True),
        sa.Column(
            "queued_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["request_id"], ["access_requests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key"),
    )
    op.create_index(
        "ix_access_request_email_outbox_request_id", "access_request_email_outbox", ["request_id"]
    )

    op.create_table(
        "access_request_delivery_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("outbox_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=64), nullable=False),
        sa.Column("error_classification", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "attempted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["outbox_id"], ["access_request_email_outbox.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_access_request_delivery_attempts_outbox_id",
        "access_request_delivery_attempts",
        ["outbox_id"],
    )

    op.create_table(
        "access_request_approval_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("reviewer_user_id", sa.String(length=128), nullable=False),
        sa.Column("reviewer_name", sa.String(length=256), nullable=False),
        sa.Column("reviewer_email", sa.String(length=320), nullable=False),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["request_id"], ["access_requests.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_access_request_approval_records_request_id",
        "access_request_approval_records",
        ["request_id"],
    )


def downgrade() -> None:
    op.drop_table("access_request_approval_records")
    op.drop_table("access_request_delivery_attempts")
    op.drop_table("access_request_email_outbox")
    op.drop_table("access_request_events")
    op.drop_table("access_request_items")
    op.drop_table("access_requests")
    op.drop_table("workload_owner_mappings")
    op.drop_table("workload_permission_findings")
