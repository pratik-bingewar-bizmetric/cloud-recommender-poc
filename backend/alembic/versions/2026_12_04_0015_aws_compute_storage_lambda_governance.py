"""Phase D9.6.2D: AWS Compute, Storage, Lambda & Governance Persistence.

Revision ID: 2026_12_04_0015
Revises: 2026_12_03_0014
Create Date: 2026-12-04
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2026_12_04_0015"
down_revision = "2026_12_03_0014"
branch_labels = None
depends_on = None


def _json_type() -> sa.JSON[sa.Any]:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "aws_lambda_functions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=140), nullable=False),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("region", sa.String(length=32), nullable=False),
        sa.Column("function_name", sa.String(length=256), nullable=False),
        sa.Column("function_arn", sa.String(length=512), nullable=True),
        sa.Column("runtime", sa.String(length=64), nullable=True),
        sa.Column("memory_mb", sa.Integer(), nullable=True),
        sa.Column("timeout_seconds", sa.Integer(), nullable=True),
        sa.Column(
            "architectures_json", _json_type(), nullable=False, server_default=sa.text("'[]'")
        ),
        sa.Column("last_modified", sa.String(length=64), nullable=True),
        sa.Column("role_arn", sa.String(length=512), nullable=True),
        sa.Column("role_name", sa.String(length=256), nullable=True),
        sa.Column("role_status", sa.String(length=48), nullable=False),
        sa.Column(
            "logging_config_json", _json_type(), nullable=False, server_default=sa.text("'{}'")
        ),
        sa.Column("cfn_stack_name", sa.String(length=256), nullable=True),
        sa.Column("runtime_lifecycle_status", sa.String(length=48), nullable=False),
        sa.Column(
            "last_synced_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_key", "connection_id", "region", "function_name", name="uq_aws_lambda_fn"
        ),
    )
    op.create_index(
        "ix_aws_lambda_owner_conn", "aws_lambda_functions", ["owner_key", "connection_id"]
    )

    op.create_table(
        "aws_s3_buckets",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=140), nullable=False),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("bucket_name", sa.String(length=256), nullable=False),
        sa.Column("bucket_region", sa.String(length=32), nullable=True),
        sa.Column("creation_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("versioning_status", sa.String(length=32), nullable=True),
        sa.Column("encryption_algorithm", sa.String(length=64), nullable=True),
        sa.Column(
            "public_access_block_json", _json_type(), nullable=False, server_default=sa.text("'{}'")
        ),
        sa.Column("lifecycle_rules_count", sa.Integer(), nullable=True),
        sa.Column("storage_bytes", sa.Float(), nullable=True),
        sa.Column("object_count", sa.Float(), nullable=True),
        sa.Column(
            "last_synced_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_key", "connection_id", "bucket_name", name="uq_aws_s3_bucket"),
    )
    op.create_index("ix_aws_s3_owner_conn", "aws_s3_buckets", ["owner_key", "connection_id"])

    op.create_table(
        "aws_historical_resource_signals",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=140), nullable=False),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("region", sa.String(length=32), nullable=False),
        sa.Column("service", sa.String(length=48), nullable=False),
        sa.Column("resource_id", sa.String(length=256), nullable=False),
        sa.Column("lifecycle_classification", sa.String(length=64), nullable=False),
        sa.Column("descriptor_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retention_days", sa.Integer(), nullable=True),
        sa.Column(
            "last_synced_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_key",
            "connection_id",
            "region",
            "service",
            "resource_id",
            name="uq_aws_hist_signal",
        ),
    )
    op.create_index(
        "ix_aws_hist_owner_conn", "aws_historical_resource_signals", ["owner_key", "connection_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_aws_hist_owner_conn", table_name="aws_historical_resource_signals")
    op.drop_table("aws_historical_resource_signals")
    op.drop_index("ix_aws_s3_owner_conn", table_name="aws_s3_buckets")
    op.drop_table("aws_s3_buckets")
    op.drop_index("ix_aws_lambda_owner_conn", table_name="aws_lambda_functions")
    op.drop_table("aws_lambda_functions")
