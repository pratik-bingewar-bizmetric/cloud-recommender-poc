"""Add credential_expires_at to cloud_connections.

Revision ID: 2026_12_09_0023
Revises: 2026_12_05_0022
Create Date: 2026-12-09 14:54:00
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "2026_12_09_0023"
down_revision = "2026_12_05_0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("cloud_connections")}
    if "credential_expires_at" not in cols:
        op.add_column(
            "cloud_connections",
            sa.Column("credential_expires_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("cloud_connections")}
    if "credential_expires_at" in cols:
        op.drop_column("cloud_connections", "credential_expires_at")
