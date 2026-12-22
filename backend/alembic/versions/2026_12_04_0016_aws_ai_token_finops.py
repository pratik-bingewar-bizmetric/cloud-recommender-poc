"""Phase T1: AWS AI Token Economics Invocation Operational Persistence.

Revision ID: 2026_12_04_0016
Revises: 2026_12_04_0015
Create Date: 2026-12-04
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2026_12_04_0016"
down_revision = "2026_12_04_0015"
branch_labels = None
depends_on = None


def _json_type() -> sa.JSON[sa.Any]:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "aws_bedrock_invocation_records",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=140), nullable=False),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("region", sa.String(length=32), nullable=False),
        sa.Column("request_id", sa.String(length=128), nullable=False),
        sa.Column("event_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model_id", sa.String(length=256), nullable=False),
        sa.Column("operation", sa.String(length=64), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_read_input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_write_input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("estimated_cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("pricing_status", sa.String(length=32), nullable=False),
        sa.Column("attribution_json", _json_type(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "last_synced_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_key", "connection_id", "region", "request_id", name="uq_aws_bedrock_inv_dedup"
        ),
    )
    op.create_index(
        "ix_aws_bedrock_inv_owner_conn",
        "aws_bedrock_invocation_records",
        ["owner_key", "connection_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_aws_bedrock_inv_owner_conn", table_name="aws_bedrock_invocation_records")
    op.drop_table("aws_bedrock_invocation_records")
