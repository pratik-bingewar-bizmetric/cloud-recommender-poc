"""Phase 05.1-G closure: backfill charge ownership & source identity, add unique index, create non-BYPASSRLS role.

Revision ID: 2026_12_16_0026
Revises: 2026_12_16_0025
Create Date: 2026-12-16 17:55:00
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "2026_12_16_0026"
down_revision = "2026_12_16_0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if bind.dialect.name == "postgresql":
        # 1. Backfill source_namespace & charge_ownership_key without modifying any financial figures
        op.execute(
            sa.text(
                """
                UPDATE billing_usage_records
                SET source_namespace = COALESCE(source_namespace, 'databricks.system.billing.usage'),
                    charge_ownership_key = COALESCE(
                        charge_ownership_key,
                        LOWER(cloud) || ':' || COALESCE(account_id, '') || ':' || workspace_id || ':' || record_id || ':' || COALESCE(record_type, 'ORIGINAL')
                    )
                WHERE source_namespace IS NULL OR charge_ownership_key IS NULL
                """
            )
        )

        # 2. Enforce database-level uniqueness on (tenant_id, source_namespace, workspace_id, source_row_hash)
        existing_indexes = {ix["name"] for ix in inspector.get_indexes("billing_usage_records")}
        if "uq_billing_usage_source_identity" not in existing_indexes:
            op.create_index(
                "uq_billing_usage_source_identity",
                "billing_usage_records",
                ["tenant_id", "source_namespace", "workspace_id", "source_row_hash"],
                unique=True,
            )

        # 3. Ensure non-superuser, non-BYPASSRLS runtime role exists for RLS verification
        op.execute(
            sa.text(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') THEN
                        CREATE ROLE finops_app_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                    END IF;
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') THEN
                        GRANT USAGE ON SCHEMA public TO finops_app_runtime;
                        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO finops_app_runtime;
                    END IF;
                EXCEPTION WHEN insufficient_privilege THEN
                    NULL;
                END $$;
                """
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if bind.dialect.name == "postgresql":
        existing_indexes = {ix["name"] for ix in inspector.get_indexes("billing_usage_records")}
        if "uq_billing_usage_source_identity" in existing_indexes:
            op.drop_index("uq_billing_usage_source_identity", table_name="billing_usage_records")
