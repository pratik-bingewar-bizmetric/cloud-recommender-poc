"""Phase T1.3D: persisted validated AWS AI token-optimization recommendation sets (additive new table).

Revision ID: 2026_12_05_0019
Revises: 2026_12_05_0018
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "2026_12_05_0019"
down_revision = "2026_12_05_0018"
branch_labels = None
depends_on = None


def _json() -> sa.types.TypeEngine[object]:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "aws_ai_recommendation_sets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("owner_key", sa.String(140), nullable=False),
        sa.Column("connection_id", sa.String(64), nullable=False),
        sa.Column("evidence_period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence_period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence_fingerprint", sa.String(64), nullable=False),
        sa.Column("generation_source", sa.String(32), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(96), nullable=False),
        sa.Column("prompt_version", sa.String(48), nullable=False),
        sa.Column("schema_version", sa.String(32), nullable=False),
        sa.Column("recommendations_json", _json(), nullable=False),
        sa.Column("rejected_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rejection_reasons_json", _json(), nullable=False),
        sa.Column("financial_assumptions_json", _json(), nullable=False),
        sa.Column("calculation_provenance", sa.Text(), nullable=False, server_default=""),
        sa.Column("usage_json", _json(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_key",
            "connection_id",
            "evidence_period_start",
            "evidence_period_end",
            "evidence_fingerprint",
            "generation_source",
            "model",
            "prompt_version",
            name="uq_aws_ai_rec_set",
        ),
    )
    op.create_index(
        "ix_aws_ai_rec_owner_conn_created",
        "aws_ai_recommendation_sets",
        ["owner_key", "connection_id", "created_at"],
    )
    op.create_index(
        "ix_aws_ai_recommendation_sets_tenant_id", "aws_ai_recommendation_sets", ["tenant_id"]
    )
    op.create_index(
        "ix_aws_ai_recommendation_sets_owner_key", "aws_ai_recommendation_sets", ["owner_key"]
    )
    op.create_index(
        "ix_aws_ai_recommendation_sets_connection_id",
        "aws_ai_recommendation_sets",
        ["connection_id"],
    )


def downgrade() -> None:
    op.drop_table("aws_ai_recommendation_sets")
