"""Runtime roles, sequence grants, and 11-table fail-closed RLS policy fix.

Revision ID: 2026_12_16_0027
Revises: 2026_12_16_0026
Create Date: 2026-12-16 18:30:00

Migration 0025 instantiated ``sa.inspect(bind)`` once before creating the four
``finops_*`` tables, so ``inspector.has_table(tbl)`` returned ``False`` for them
and only 7 of 11 tables received ``ENABLE/FORCE ROW LEVEL SECURITY`` and
``tenant_isolation_policy``.  This additive migration ensures all 11 tables
have ``tenant_id``, RLS enabled + forced, fail-closed ``tenant_isolation_policy``
when ``app.require_tenant_context = 'on'``, and full table + sequence grants
for the non-BYPASSRLS ``finops_app_runtime`` role.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "2026_12_16_0027"
down_revision = "2026_12_16_0026"
branch_labels = None
depends_on = None

_RLS_TABLES: tuple[str, ...] = (
    "billing_usage_records",
    "billing_price_records",
    "databricks_ingestion_checkpoints",
    "databricks_job_snapshots",
    "databricks_compute_snapshots",
    "databricks_ai_invocation_records",
    "databricks_optimization_recommendations",
    "finops_ingestion_jobs",
    "finops_ingestion_batches",
    "finops_resource_history",
    "finops_alert_events",
)

_FAIL_CLOSED_POLICY_EXPR = (
    "CASE "
    "WHEN current_setting('app.require_tenant_context', true) = 'on' THEN "
    "NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL "
    "AND tenant_id = current_setting('app.current_tenant_id', true) "
    "ELSE "
    "tenant_id = COALESCE(NULLIF(current_setting('app.current_tenant_id', true), ''), 'default') "
    "END"
)

_LEGACY_POLICY_EXPR = (
    "tenant_id = COALESCE(NULLIF(current_setting('app.current_tenant_id', true), ''), 'default')"
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    for tbl in _RLS_TABLES:
        if not inspector.has_table(tbl):
            continue
        cols = {c["name"] for c in inspector.get_columns(tbl)}
        if "tenant_id" not in cols:
            op.add_column(
                tbl,
                sa.Column("tenant_id", sa.String(128), nullable=False, server_default="default"),
            )
            op.create_index(f"ix_{tbl}_tenant_id", tbl, ["tenant_id"])

    if bind.dialect.name == "postgresql":
        # Fresh inspector after any DDL above
        inspector = sa.inspect(bind)
        for tbl in _RLS_TABLES:
            if not inspector.has_table(tbl):
                continue
            op.execute(sa.text(f'ALTER TABLE "{tbl}" ENABLE ROW LEVEL SECURITY'))
            op.execute(sa.text(f'ALTER TABLE "{tbl}" FORCE ROW LEVEL SECURITY'))
            op.execute(sa.text(f'DROP POLICY IF EXISTS tenant_isolation_policy ON "{tbl}"'))
            op.execute(
                sa.text(
                    f'CREATE POLICY tenant_isolation_policy ON "{tbl}" '
                    f"USING ({_FAIL_CLOSED_POLICY_EXPR}) "
                    f"WITH CHECK ({_FAIL_CLOSED_POLICY_EXPR})"
                )
            )

        op.execute(
            sa.text(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') THEN
                        CREATE ROLE finops_app_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                    ELSE
                        ALTER ROLE finops_app_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
                    END IF;
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') THEN
                        GRANT USAGE ON SCHEMA public TO finops_app_runtime;
                        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO finops_app_runtime;
                        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO finops_app_runtime;
                        ALTER DEFAULT PRIVILEGES IN SCHEMA public
                            GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO finops_app_runtime;
                        ALTER DEFAULT PRIVILEGES IN SCHEMA public
                            GRANT USAGE, SELECT ON SEQUENCES TO finops_app_runtime;
                    END IF;
                EXCEPTION WHEN insufficient_privilege THEN
                    NULL;
                END $$;
                """
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        inspector = sa.inspect(bind)
        for tbl in _RLS_TABLES:
            if not inspector.has_table(tbl):
                continue
            op.execute(sa.text(f'DROP POLICY IF EXISTS tenant_isolation_policy ON "{tbl}"'))
            op.execute(
                sa.text(
                    f'CREATE POLICY tenant_isolation_policy ON "{tbl}" '
                    f"USING ({_LEGACY_POLICY_EXPR}) "
                    f"WITH CHECK ({_LEGACY_POLICY_EXPR})"
                )
            )
