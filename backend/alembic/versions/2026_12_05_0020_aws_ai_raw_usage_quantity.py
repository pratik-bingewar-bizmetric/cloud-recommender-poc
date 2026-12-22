"""Phase T1.3A+: preserve the raw provider usage quantity string (additive, nullable).

Revision ID: 2026_12_05_0020
Revises: 2026_12_05_0019
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "2026_12_05_0020"
down_revision = "2026_12_05_0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "aws_ai_billing_snapshots",
        sa.Column("raw_usage_quantity", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("aws_ai_billing_snapshots", "raw_usage_quantity")
