"""Phase T1.3A: additive provenance for AWS AI billing snapshots and period-aware identity.

Adds nullable provenance columns (existing rows are preserved untouched) and widens the
unique identity to include ``billing_period_end`` so a daily and a monthly snapshot that
start on the same day can coexist.

Revision ID: 2026_12_05_0018
Revises: 2026_12_04_0017
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "2026_12_05_0018"
down_revision = "2026_12_04_0017"
branch_labels = None
depends_on = None

_TABLE = "aws_ai_billing_snapshots"


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("source_granularity", sa.String(length=16), nullable=True))
    op.add_column(_TABLE, sa.Column("billing_source", sa.String(length=48), nullable=True))
    op.add_column(_TABLE, sa.Column("sync_run_id", sa.String(length=64), nullable=True))
    op.add_column(_TABLE, sa.Column("query_start", sa.DateTime(timezone=True), nullable=True))
    op.add_column(_TABLE, sa.Column("query_end", sa.DateTime(timezone=True), nullable=True))
    op.add_column(_TABLE, sa.Column("source_complete", sa.Boolean(), nullable=True))
    op.add_column(_TABLE, sa.Column("raw_unblended_cost", sa.String(length=64), nullable=True))
    op.drop_constraint("uq_aws_ai_bill_snap", _TABLE, type_="unique")
    op.create_unique_constraint(
        "uq_aws_ai_bill_snap",
        _TABLE,
        [
            "owner_key",
            "connection_id",
            "billing_period_start",
            "billing_period_end",
            "service_name",
            "usage_type",
            "region",
        ],
    )


def downgrade() -> None:
    # NOTE: recreating the narrower identity fails if daily/monthly rows now share a start date.
    op.drop_constraint("uq_aws_ai_bill_snap", _TABLE, type_="unique")
    op.create_unique_constraint(
        "uq_aws_ai_bill_snap",
        _TABLE,
        [
            "owner_key",
            "connection_id",
            "billing_period_start",
            "service_name",
            "usage_type",
            "region",
        ],
    )
    for col in (
        "raw_unblended_cost",
        "source_complete",
        "query_end",
        "query_start",
        "sync_run_id",
        "billing_source",
        "source_granularity",
    ):
        op.drop_column(_TABLE, col)
