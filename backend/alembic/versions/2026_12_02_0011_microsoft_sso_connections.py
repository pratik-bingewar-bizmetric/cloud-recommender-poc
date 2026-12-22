"""Phase D9.3: Microsoft SSO account connections, OAuth state, and sender attribution.

Revision ID: 2026_12_02_0011
Revises: 2026_12_02_0010
Create Date: 2026-12-02 17:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "2026_12_02_0011"
down_revision = "2026_12_02_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "microsoft_account_connections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_key", sa.String(256), nullable=False, index=True),
        sa.Column("finops_user_id", sa.String(128), nullable=False),
        sa.Column("finops_tenant_id", sa.String(128), nullable=False),
        sa.Column("ms_oid", sa.String(128), nullable=False),
        sa.Column("ms_tid", sa.String(128), nullable=False),
        sa.Column("display_name", sa.String(256), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("organization", sa.String(256), nullable=True),
        sa.Column("scopes_json", sa.JSON(), nullable=False),
        sa.Column("mail_send_authorized", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("connection_status", sa.String(32), nullable=False, server_default="connected"),
        sa.Column("encryption_kid", sa.String(64), nullable=True),
        sa.Column("encrypted_access_token", sa.LargeBinary(), nullable=True),
        sa.Column("encrypted_refresh_token", sa.LargeBinary(), nullable=True),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_connected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disconnected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("owner_key", name="uq_ms_account_conn_owner"),
    )

    op.create_table(
        "microsoft_oauth_states",
        sa.Column("state", sa.String(128), primary_key=True),
        sa.Column("nonce", sa.String(128), nullable=False),
        sa.Column("code_verifier", sa.String(256), nullable=False),
        sa.Column("owner_key", sa.String(256), nullable=False, index=True),
        sa.Column("finops_user_id", sa.String(128), nullable=False),
        sa.Column("finops_tenant_id", sa.String(128), nullable=False),
        sa.Column("return_to", sa.String(512), nullable=False),
        sa.Column("pending_request_context_json", sa.JSON(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )

    op.add_column("access_requests", sa.Column("sender_email", sa.String(320), nullable=True))
    op.add_column("access_requests", sa.Column("sender_name", sa.String(256), nullable=True))
    op.add_column(
        "access_request_email_outbox",
        sa.Column("sender_email", sa.String(320), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("access_request_email_outbox", "sender_email")
    op.drop_column("access_requests", "sender_name")
    op.drop_column("access_requests", "sender_email")
    op.drop_table("microsoft_oauth_states")
    op.drop_table("microsoft_account_connections")
