"""Phase D9.6.2A: AWS Observability & Network Intelligence persistence tables.

Revision ID: 2026_12_03_0012
Revises: 2026_12_02_0011
Create Date: 2026-12-03 23:25:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "2026_12_03_0012"
down_revision = "2026_12_02_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "aws_observability_metric_points",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False, index=True),
        sa.Column("owner_key", sa.String(256), nullable=False, index=True),
        sa.Column("connection_id", sa.String(128), nullable=False, index=True),
        sa.Column("account_id", sa.String(64), nullable=False, index=True),
        sa.Column("region", sa.String(64), nullable=False, index=True),
        sa.Column("resource_id", sa.String(256), nullable=False, index=True),
        sa.Column("namespace", sa.String(128), nullable=False),
        sa.Column("metric_name", sa.String(128), nullable=False),
        sa.Column("dimensions_hash", sa.String(64), nullable=False),
        sa.Column("dimensions_json", sa.JSON(), nullable=False),
        sa.Column("bucket_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("statistic", sa.String(32), nullable=False),
        sa.Column("unit", sa.String(64), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("data_source", sa.String(64), nullable=False, default="aws_cloudwatch_sdk"),
        sa.Column("collection_status", sa.String(64), nullable=False, default="LIVE"),
        sa.Column(
            "collected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "resource_id",
            "namespace",
            "metric_name",
            "dimensions_hash",
            "bucket_timestamp",
            "statistic",
            name="uq_aws_obs_metric_point",
        ),
    )

    op.create_table(
        "aws_cloudtrail_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False, index=True),
        sa.Column("owner_key", sa.String(256), nullable=False, index=True),
        sa.Column("connection_id", sa.String(128), nullable=False, index=True),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("region", sa.String(64), nullable=False, index=True),
        sa.Column("event_id", sa.String(128), nullable=False),
        sa.Column("event_name", sa.String(256), nullable=False),
        sa.Column("event_source", sa.String(256), nullable=False),
        sa.Column("event_time", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("read_only", sa.Boolean(), nullable=True),
        sa.Column("actor", sa.String(256), nullable=True),
        sa.Column("error_code", sa.String(128), nullable=True),
        sa.Column("resources_json", sa.JSON(), nullable=False),
        sa.Column(
            "collected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "event_id",
            name="uq_aws_cloudtrail_event_dedup",
        ),
    )


def downgrade() -> None:
    op.drop_table("aws_cloudtrail_events")
    op.drop_table("aws_observability_metric_points")
