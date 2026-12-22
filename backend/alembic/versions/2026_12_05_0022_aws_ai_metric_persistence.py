"""Phase T1.3C+: persist approved CloudWatch query windows and actual datapoints (additive new tables).

Revision ID: 2026_12_05_0022
Revises: 2026_12_05_0021
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "2026_12_05_0022"
down_revision = "2026_12_05_0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "aws_ai_metric_queries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_key", sa.String(140), nullable=False),
        sa.Column("connection_id", sa.String(64), nullable=False),
        sa.Column("region", sa.String(32), nullable=False),
        sa.Column("namespace", sa.String(48), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_seconds", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("datapoint_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pages", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("evidence", sa.String(300), nullable=False, server_default=""),
        sa.Column("sync_run_id", sa.String(64), nullable=False),
        sa.Column(
            "retrieved_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "namespace",
            "window_start",
            "window_end",
            "period_seconds",
            name="uq_aws_ai_metric_query",
        ),
    )
    op.create_index("ix_aws_ai_metric_queries_owner_key", "aws_ai_metric_queries", ["owner_key"])
    op.create_index(
        "ix_aws_ai_metric_queries_connection_id", "aws_ai_metric_queries", ["connection_id"]
    )
    op.create_table(
        "aws_ai_metric_datapoints",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_key", sa.String(140), nullable=False),
        sa.Column("connection_id", sa.String(64), nullable=False),
        sa.Column("region", sa.String(32), nullable=False),
        sa.Column("namespace", sa.String(48), nullable=False),
        sa.Column("metric_name", sa.String(64), nullable=False),
        sa.Column("statistic", sa.String(16), nullable=False),
        sa.Column("period_seconds", sa.Integer(), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("value", sa.Numeric(24, 6), nullable=False),
        sa.Column("sync_run_id", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "namespace",
            "metric_name",
            "statistic",
            "period_seconds",
            "ts",
            name="uq_aws_ai_metric_datapoint",
        ),
    )
    op.create_index(
        "ix_aws_ai_metric_datapoints_owner_key", "aws_ai_metric_datapoints", ["owner_key"]
    )
    op.create_index(
        "ix_aws_ai_metric_datapoints_connection_id", "aws_ai_metric_datapoints", ["connection_id"]
    )


def downgrade() -> None:
    op.drop_table("aws_ai_metric_datapoints")
    op.drop_table("aws_ai_metric_queries")
