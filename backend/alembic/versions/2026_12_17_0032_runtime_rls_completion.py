"""Phase 05.8-H.1 P0: complete tenant RLS coverage and narrow scheduler tenant directory.

- ENABLE + FORCE row-level security with a fail-closed tenant policy on every tenant-owned table
  that had none (audit of all public tables with tenant_id / owner_key / owner_tid columns).
- ``finops_schedulable_tenants()``: SECURITY DEFINER directory returning tenant identifiers only,
  so the restricted worker can discover tenants without unrestricted access to financial data.
- Grants the restricted ``finops_app_runtime`` role DML on the newly protected tables.

Documented exceptions (no tenant RLS in this revision; see docs/FINOPS_PHASE_05_8H1_ACCEPTANCE.md):
app_user_sessions, microsoft_oauth_states (pre-authentication lookups by unguessable token/state),
notification_events, notification_device_subscriptions, notification_preferences (cross-tenant
outbox delivery worker), access_requests (email approval-link flow not yet tenant-bound).

Revision ID: 2026_12_17_0032
Revises: 2026_12_17_0031
"""

from __future__ import annotations

from alembic import op

revision = "2026_12_17_0032"
down_revision = "2026_12_17_0031"
branch_labels = None
depends_on = None

_SETTING = "COALESCE(current_setting('app.current_tenant_id', true), '')"

# table -> SQL expression yielding the row's tenant (compared case-insensitively).
TENANT_EXPR: dict[str, str] = {
    **dict.fromkeys(
        (
            "databricks_complexity_assessments",
            "databricks_compute_utilization",
            "databricks_cost_attributions",
            "databricks_dbu_usage_records",
            "databricks_job_runs",
            "databricks_job_tasks",
            "databricks_optimization_runs",
            "databricks_source_findings",
            "databricks_source_records",
        ),
        "tenant_id",
    ),
    **dict.fromkeys(
        (
            "aws_ai_billing_query_periods",
            "aws_ai_metric_datapoints",
            "aws_ai_metric_queries",
            "azure_billing_snapshots",
            "azure_billing_sync_states",
            "azure_provider_billing_services",
            "azure_token_telemetry",
            "microsoft_account_connections",
        ),
        "split_part(owner_key, ':', 1)",
    ),
    **dict.fromkeys(
        (
            "aws_ai_billing_snapshots",
            "aws_ai_recommendation_sets",
            "aws_bedrock_invocation_records",
            "aws_cloudtrail_events",
            "aws_database_recovery_points",
            "aws_database_resources",
            "aws_glue_job_runs",
            "aws_glue_jobs",
            "aws_glue_workflows",
            "aws_historical_resource_signals",
            "aws_lambda_functions",
            "aws_observability_metric_points",
            "aws_s3_buckets",
            "workload_owner_mappings",
            "workload_permission_findings",
        ),
        "COALESCE(NULLIF(tenant_id, ''), split_part(owner_key, ':', 1))",
    ),
    "cloud_connections": "owner_tid",
}

POLICY = "tenant_isolation_policy"


def upgrade() -> None:
    for table, expr in TENANT_EXPR.items():
        predicate = f"{_SETTING} <> '' AND lower({expr}) = lower({_SETTING})"
        op.execute(
            f"""
            DO $$
            BEGIN
                IF to_regclass('public.{table}') IS NOT NULL THEN
                    EXECUTE 'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY';
                    EXECUTE 'ALTER TABLE {table} FORCE ROW LEVEL SECURITY';
                    EXECUTE 'DROP POLICY IF EXISTS {POLICY} ON {table}';
                    EXECUTE $p$CREATE POLICY {POLICY} ON {table}
                        USING ({predicate}) WITH CHECK ({predicate})$p$;
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') THEN
                        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO finops_app_runtime';
                    END IF;
                END IF;
            END
            $$;
            """
        )

    # Narrow tenant directory for the scheduler: identifiers only, fixed search_path.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION finops_schedulable_tenants()
        RETURNS TABLE (tenant_id text)
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $$
            SELECT DISTINCT s.tenant_id::text
              FROM public.customer_refresh_settings s
             WHERE s.tenant_id IS NOT NULL AND s.tenant_id <> ''
            UNION
            SELECT DISTINCT j.tenant_id::text
              FROM public.finops_ingestion_jobs j
             WHERE j.tenant_id IS NOT NULL AND j.tenant_id <> ''
               AND j.status <> 'DEAD_LETTER'
        $$;
        """
    )
    op.execute("REVOKE ALL ON FUNCTION finops_schedulable_tenants() FROM PUBLIC")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finops_app_runtime') THEN
                GRANT EXECUTE ON FUNCTION finops_schedulable_tenants() TO finops_app_runtime;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS finops_schedulable_tenants()")
    for table in TENANT_EXPR:
        op.execute(
            f"""
            DO $$
            BEGIN
                IF to_regclass('public.{table}') IS NOT NULL THEN
                    EXECUTE 'DROP POLICY IF EXISTS {POLICY} ON {table}';
                    EXECUTE 'ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY';
                    EXECUTE 'ALTER TABLE {table} DISABLE ROW LEVEL SECURITY';
                END IF;
            END
            $$;
            """
        )
