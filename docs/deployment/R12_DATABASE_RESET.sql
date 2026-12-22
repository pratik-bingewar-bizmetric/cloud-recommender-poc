-- R12_DATABASE_RESET.sql
-- Purpose: Drop all application tables and functions from the Azure FinOps database
--          to prepare for fresh schema migration (0001-0034) and business data import.
--
-- Target:  pgdb-digitalasset.postgres.database.azure.com / unifiedcloudfinops
-- Safety:  Transaction-wrapped. Default mode is DRY RUN (ROLLBACK).
--          Change the final ROLLBACK to COMMIT for actual execution.
--
-- Constraints:
--   - Does NOT drop the database itself
--   - Does NOT drop the public schema
--   - Does NOT use CASCADE (explicit table list only)
--   - TRUNCATES alembic_version (preserves the table for Alembic to detect)
--   - All DROP statements are idempotent (IF EXISTS)
--
-- Generated: 2026-12-22  Commit: 4fcb30d  Branch: fix/azure-postgres-runtime-compatibility

BEGIN;

-- ============================================================================
-- PHASE 1: Drop SECURITY DEFINER functions (they reference table types)
-- ============================================================================
DROP FUNCTION IF EXISTS public.finops_schedulable_tenants();
DROP FUNCTION IF EXISTS public.safe_read_notification_events(uuid);
DROP FUNCTION IF EXISTS public.safe_read_notification_delivery_attempts(uuid);
DROP FUNCTION IF EXISTS public.safe_read_access_requests(text);
DROP FUNCTION IF EXISTS public.safe_read_access_request_items(uuid);

-- ============================================================================
-- PHASE 2: Drop tables with FK dependencies first (access_request children)
-- ============================================================================
DROP TABLE IF EXISTS public.access_request_approval_records;
DROP TABLE IF EXISTS public.access_request_delivery_attempts;
DROP TABLE IF EXISTS public.access_request_email_outbox;
DROP TABLE IF EXISTS public.access_request_events;
DROP TABLE IF EXISTS public.access_request_items;
DROP TABLE IF EXISTS public.access_requests;

-- ============================================================================
-- PHASE 3: Drop all remaining application tables (alphabetical, no FKs between them)
-- ============================================================================
DROP TABLE IF EXISTS public.app_user_sessions;
DROP TABLE IF EXISTS public.app_users;
DROP TABLE IF EXISTS public.aws_ai_billing_query_periods;
DROP TABLE IF EXISTS public.aws_ai_billing_snapshots;
DROP TABLE IF EXISTS public.aws_ai_metric_datapoints;
DROP TABLE IF EXISTS public.aws_ai_metric_queries;
DROP TABLE IF EXISTS public.aws_ai_recommendation_sets;
DROP TABLE IF EXISTS public.aws_bedrock_invocation_records;
DROP TABLE IF EXISTS public.aws_cloudtrail_events;
DROP TABLE IF EXISTS public.aws_database_recovery_points;
DROP TABLE IF EXISTS public.aws_database_resources;
DROP TABLE IF EXISTS public.aws_glue_job_runs;
DROP TABLE IF EXISTS public.aws_glue_jobs;
DROP TABLE IF EXISTS public.aws_glue_workflows;
DROP TABLE IF EXISTS public.aws_historical_resource_signals;
DROP TABLE IF EXISTS public.aws_lambda_functions;
DROP TABLE IF EXISTS public.aws_observability_metric_points;
DROP TABLE IF EXISTS public.aws_s3_buckets;
DROP TABLE IF EXISTS public.azure_billing_snapshots;
DROP TABLE IF EXISTS public.azure_billing_sync_states;
DROP TABLE IF EXISTS public.azure_provider_billing_services;
DROP TABLE IF EXISTS public.azure_token_telemetry;
DROP TABLE IF EXISTS public.billing_approval_tokens;
DROP TABLE IF EXISTS public.billing_calculation_versions;
DROP TABLE IF EXISTS public.billing_ingestion_runs;
DROP TABLE IF EXISTS public.billing_price_records;
DROP TABLE IF EXISTS public.billing_reconciliation_results;
DROP TABLE IF EXISTS public.billing_scope_snapshots;
DROP TABLE IF EXISTS public.billing_source_checkpoints;
DROP TABLE IF EXISTS public.billing_usage_records;
DROP TABLE IF EXISTS public.cloud_connection_audit_events;
DROP TABLE IF EXISTS public.cloud_connection_capabilities;
DROP TABLE IF EXISTS public.cloud_connections;
DROP TABLE IF EXISTS public.cloud_service_catalog;
DROP TABLE IF EXISTS public.customer_active_sessions;
DROP TABLE IF EXISTS public.customer_refresh_settings;
DROP TABLE IF EXISTS public.databricks_ai_invocation_records;
DROP TABLE IF EXISTS public.databricks_complexity_assessments;
DROP TABLE IF EXISTS public.databricks_compute_snapshots;
DROP TABLE IF EXISTS public.databricks_compute_utilization;
DROP TABLE IF EXISTS public.databricks_cost_attributions;
DROP TABLE IF EXISTS public.databricks_dbu_usage_records;
DROP TABLE IF EXISTS public.databricks_ingestion_checkpoints;
DROP TABLE IF EXISTS public.databricks_job_runs;
DROP TABLE IF EXISTS public.databricks_job_snapshots;
DROP TABLE IF EXISTS public.databricks_job_tasks;
DROP TABLE IF EXISTS public.databricks_optimization_recommendations;
DROP TABLE IF EXISTS public.databricks_optimization_runs;
DROP TABLE IF EXISTS public.databricks_sku_pricing_records;
DROP TABLE IF EXISTS public.databricks_source_findings;
DROP TABLE IF EXISTS public.databricks_source_records;
DROP TABLE IF EXISTS public.finops_alert_events;
DROP TABLE IF EXISTS public.finops_daily_cost_rollups;
DROP TABLE IF EXISTS public.finops_ingestion_batches;
DROP TABLE IF EXISTS public.finops_ingestion_jobs;
DROP TABLE IF EXISTS public.finops_refresh_history;
DROP TABLE IF EXISTS public.finops_resource_history;
DROP TABLE IF EXISTS public.microsoft_account_connections;
DROP TABLE IF EXISTS public.microsoft_oauth_states;
DROP TABLE IF EXISTS public.notification_delivery_attempts;
DROP TABLE IF EXISTS public.notification_device_subscriptions;
DROP TABLE IF EXISTS public.notification_events;
DROP TABLE IF EXISTS public.notification_preferences;
DROP TABLE IF EXISTS public.workload_owner_mappings;
DROP TABLE IF EXISTS public.workload_permission_findings;
DROP TABLE IF EXISTS public.workload_profiles;

-- ============================================================================
-- PHASE 4: Truncate alembic_version (preserve table, clear revision pointer)
-- ============================================================================
TRUNCATE TABLE public.alembic_version;

-- ============================================================================
-- VERIFICATION: Count remaining tables (should be 1: alembic_version)
-- ============================================================================
DO $$
DECLARE
    remaining_count integer;
BEGIN
    SELECT count(*) INTO remaining_count
    FROM pg_tables WHERE schemaname = 'public';

    IF remaining_count != 1 THEN
        RAISE WARNING 'Expected 1 remaining table (alembic_version), found %', remaining_count;
    ELSE
        RAISE NOTICE 'Reset verified: % table remaining (alembic_version)', remaining_count;
    END IF;
END $$;

-- ============================================================================
-- DRY RUN: Change ROLLBACK to COMMIT for actual execution
-- ============================================================================
ROLLBACK;
