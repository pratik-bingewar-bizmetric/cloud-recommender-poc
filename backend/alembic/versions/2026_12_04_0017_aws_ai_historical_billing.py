"""Phase T1.1: AWS AI Historical Billing Snapshots Persistence.

Revision ID: 2026_12_04_0017
Revises: 2026_12_04_0016
Create Date: 2026-12-04
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "2026_12_04_0017"
down_revision = "2026_12_04_0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "aws_ai_billing_snapshots",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=140), nullable=False),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("billing_period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("billing_period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("service_name", sa.String(length=128), nullable=False),
        sa.Column("usage_type", sa.String(length=256), nullable=False),
        sa.Column("model_alias", sa.String(length=128), nullable=True),
        sa.Column("region", sa.String(length=32), nullable=False),
        sa.Column("unit", sa.String(length=64), nullable=False),
        sa.Column("usage_quantity", sa.Numeric(18, 6), nullable=False),
        sa.Column("normalized_tokens", sa.BigInteger(), nullable=True),
        sa.Column("unblended_cost_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column("blended_cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="USD"),
        sa.Column("is_estimated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("cost_category", sa.String(length=48), nullable=False),
        sa.Column(
            "collected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_key",
            "connection_id",
            "billing_period_start",
            "service_name",
            "usage_type",
            "region",
            name="uq_aws_ai_bill_snap",
        ),
    )
    op.create_index(
        "ix_aws_ai_bill_owner_conn", "aws_ai_billing_snapshots", ["owner_key", "connection_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_aws_ai_bill_owner_conn", table_name="aws_ai_billing_snapshots")
    op.drop_table("aws_ai_billing_snapshots")
