"""Phase D9.6.2B: AWS Database Inventory & Redshift Serverless Persistence.

Revision ID: 2026_12_03_0013
Revises: 2026_12_03_0012
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2026_12_03_0013"
down_revision = "2026_12_03_0012"
branch_labels = None
depends_on = None


def _json_type() -> sa.JSON[sa.Any]:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "aws_database_resources",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=140), nullable=False),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("region", sa.String(length=32), nullable=False),
        sa.Column("service", sa.String(length=48), nullable=False),
        sa.Column("resource_type", sa.String(length=48), nullable=False),
        sa.Column("resource_id", sa.String(length=256), nullable=False),
        sa.Column("resource_name", sa.String(length=256), nullable=False),
        sa.Column("resource_arn", sa.String(length=512), nullable=True),
        sa.Column("parent_resource_id", sa.String(length=256), nullable=True),
        sa.Column("status", sa.String(length=48), nullable=False),
        sa.Column("discovery_status", sa.String(length=48), nullable=False),
        sa.Column("metadata_json", _json_type(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("tags_json", _json_type(), nullable=False, server_default=sa.text("'[]'")),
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
            "resource_type",
            "resource_id",
            name="uq_aws_db_resource",
        ),
    )
    op.create_index(
        "ix_aws_db_resources_owner_conn", "aws_database_resources", ["owner_key", "connection_id"]
    )
    op.create_index(
        "ix_aws_db_resources_service_reg", "aws_database_resources", ["service", "region"]
    )

    op.create_table(
        "aws_database_recovery_points",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("owner_key", sa.String(length=140), nullable=False),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.String(length=32), nullable=False),
        sa.Column("region", sa.String(length=32), nullable=False),
        sa.Column("service", sa.String(length=48), nullable=False),
        sa.Column("namespace_name", sa.String(length=128), nullable=True),
        sa.Column("item_type", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.String(length=256), nullable=False),
        sa.Column("status", sa.String(length=48), nullable=True),
        sa.Column("created_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_size_mb", sa.Float(), nullable=True),
        sa.Column("metadata_json", _json_type(), nullable=False, server_default=sa.text("'{}'")),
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
            "item_type",
            "item_id",
            name="uq_aws_db_recovery_point",
        ),
    )
    op.create_index(
        "ix_aws_db_rp_owner_conn", "aws_database_recovery_points", ["owner_key", "connection_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_aws_db_rp_owner_conn", table_name="aws_database_recovery_points")
    op.drop_table("aws_database_recovery_points")
    op.drop_index("ix_aws_db_resources_service_reg", table_name="aws_database_resources")
    op.drop_index("ix_aws_db_resources_owner_conn", table_name="aws_database_resources")
    op.drop_table("aws_database_resources")
