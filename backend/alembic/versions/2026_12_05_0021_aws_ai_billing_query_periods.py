"""Phase T1.3A+: ledger of provider billing periods queried (additive new table).

Revision ID: 2026_12_05_0021
Revises: 2026_12_05_0020
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "2026_12_05_0021"
down_revision = "2026_12_05_0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "aws_ai_billing_query_periods",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_key", sa.String(140), nullable=False),
        sa.Column("connection_id", sa.String(64), nullable=False),
        sa.Column("granularity", sa.String(16), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rows_returned", sa.Integer(), nullable=False),
        sa.Column("is_estimated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("source_complete", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sync_run_id", sa.String(64), nullable=False),
        sa.Column(
            "retrieved_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_key",
            "connection_id",
            "granularity",
            "period_start",
            "period_end",
            name="uq_aws_ai_bill_query_period",
        ),
    )
    op.create_index(
        "ix_aws_ai_billing_query_periods_owner_key", "aws_ai_billing_query_periods", ["owner_key"]
    )
    op.create_index(
        "ix_aws_ai_billing_query_periods_connection_id",
        "aws_ai_billing_query_periods",
        ["connection_id"],
    )


def downgrade() -> None:
    op.drop_table("aws_ai_billing_query_periods")
