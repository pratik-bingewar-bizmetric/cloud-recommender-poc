-- R12_DATABASE_VALIDATION.sql
-- Purpose: Validate Azure database state after R12 reset + migration + data import.
-- Target:  pgdb-digitalasset.postgres.database.azure.com / unifiedcloudfinops
-- Generated: 2026-12-22  Commit: 4fcb30d

-- ============================================================================
-- 1. ALEMBIC REVISION CHECK
-- ============================================================================
SELECT version_num AS alembic_revision,
       CASE WHEN version_num = '2026_12_22_0034' THEN 'PASS' ELSE 'FAIL' END AS status
FROM alembic_version;

-- ============================================================================
-- 2. TABLE COUNT CHECK (expected: 73)
-- ============================================================================
SELECT count(*) AS table_count,
       CASE WHEN count(*) = 73 THEN 'PASS' ELSE 'FAIL' END AS status
FROM pg_tables WHERE schemaname = 'public';

-- ============================================================================
-- 3. ROW COUNTS FOR MIGRATED TABLES
-- ============================================================================
-- Expected totals from local source (run each individually):
SELECT 'aws_ai_billing_query_periods' AS table_name, count(*) AS rows FROM aws_ai_billing_query_periods
UNION ALL SELECT 'aws_ai_billing_snapshots', count(*) FROM aws_ai_billing_snapshots
UNION ALL SELECT 'aws_ai_recommendation_sets', count(*) FROM aws_ai_recommendation_sets
UNION ALL SELECT 'aws_cloudtrail_events', count(*) FROM aws_cloudtrail_events
UNION ALL SELECT 'aws_database_recovery_points', count(*) FROM aws_database_recovery_points
UNION ALL SELECT 'aws_database_resources', count(*) FROM aws_database_resources
UNION ALL SELECT 'aws_glue_jobs', count(*) FROM aws_glue_jobs
UNION ALL SELECT 'aws_historical_resource_signals', count(*) FROM aws_historical_resource_signals
UNION ALL SELECT 'aws_observability_metric_points', count(*) FROM aws_observability_metric_points
UNION ALL SELECT 'aws_s3_buckets', count(*) FROM aws_s3_buckets
UNION ALL SELECT 'azure_billing_snapshots', count(*) FROM azure_billing_snapshots
UNION ALL SELECT 'azure_billing_sync_states', count(*) FROM azure_billing_sync_states
UNION ALL SELECT 'azure_provider_billing_services', count(*) FROM azure_provider_billing_services
UNION ALL SELECT 'azure_token_telemetry', count(*) FROM azure_token_telemetry
UNION ALL SELECT 'billing_ingestion_runs', count(*) FROM billing_ingestion_runs
UNION ALL SELECT 'billing_price_records', count(*) FROM billing_price_records
UNION ALL SELECT 'billing_usage_records', count(*) FROM billing_usage_records
UNION ALL SELECT 'cloud_connections', count(*) FROM cloud_connections
UNION ALL SELECT 'customer_refresh_settings', count(*) FROM customer_refresh_settings
UNION ALL SELECT 'databricks_ai_invocation_records', count(*) FROM databricks_ai_invocation_records
UNION ALL SELECT 'databricks_complexity_assessments', count(*) FROM databricks_complexity_assessments
UNION ALL SELECT 'databricks_compute_snapshots', count(*) FROM databricks_compute_snapshots
UNION ALL SELECT 'databricks_compute_utilization', count(*) FROM databricks_compute_utilization
UNION ALL SELECT 'databricks_ingestion_checkpoints', count(*) FROM databricks_ingestion_checkpoints
UNION ALL SELECT 'databricks_job_runs', count(*) FROM databricks_job_runs
UNION ALL SELECT 'databricks_job_snapshots', count(*) FROM databricks_job_snapshots
UNION ALL SELECT 'databricks_job_tasks', count(*) FROM databricks_job_tasks
UNION ALL SELECT 'databricks_optimization_recommendations', count(*) FROM databricks_optimization_recommendations
UNION ALL SELECT 'databricks_optimization_runs', count(*) FROM databricks_optimization_runs
UNION ALL SELECT 'databricks_source_records', count(*) FROM databricks_source_records
UNION ALL SELECT 'finops_daily_cost_rollups', count(*) FROM finops_daily_cost_rollups
ORDER BY table_name;

-- ============================================================================
-- 4. FINANCIAL INTEGRITY CHECK
-- ============================================================================
SELECT count(*) AS billing_row_count,
       SUM(effective_cost)::text AS effective_cost_total,
       CASE WHEN ABS(SUM(effective_cost) - 11118.475077081734984428) < 0.000001
            THEN 'PASS' ELSE 'FAIL' END AS financial_status
FROM billing_usage_records;

-- ============================================================================
-- 5. CLOUD CONNECTIONS CREDENTIAL SAFETY CHECK
-- ============================================================================
SELECT id, name, provider, auth_method, status,
       CASE WHEN secret_ciphertext IS NULL
             AND secret_kid IS NULL
             AND credential_client_id IS NULL
             AND credential_tenant_id IS NULL
            THEN 'SAFE' ELSE 'CREDENTIALS_PRESENT' END AS credential_status
FROM cloud_connections
ORDER BY name;

-- ============================================================================
-- 6. RLS POLICY CHECK (expected: 62 policies)
-- ============================================================================
SELECT count(*) AS rls_policy_count,
       CASE WHEN count(*) = 62 THEN 'PASS' ELSE 'FAIL' END AS status
FROM pg_policy p
JOIN pg_class c ON p.polrelid = c.oid
JOIN pg_namespace n ON c.relnamespace = n.oid
WHERE n.nspname = 'public';

-- ============================================================================
-- 7. FORCE RLS CHECK (all RLS-enabled tables should have FORCE)
-- ============================================================================
SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled, c.relforcerowsecurity AS force_rls
FROM pg_class c
JOIN pg_namespace n ON c.relnamespace = n.oid
WHERE n.nspname = 'public' AND c.relkind = 'r'
  AND c.relrowsecurity = true
ORDER BY c.relname;

-- ============================================================================
-- 8. SECURITY DEFINER FUNCTION CHECK (expected: 5)
-- ============================================================================
SELECT p.proname AS function_name,
       pg_get_function_identity_arguments(p.oid) AS arguments,
       CASE WHEN p.prosecdef THEN 'SECURITY_DEFINER' ELSE 'INVOKER' END AS security
FROM pg_proc p
JOIN pg_namespace n ON p.pronamespace = n.oid
WHERE n.nspname = 'public' AND p.prosecdef = true
ORDER BY p.proname;

-- ============================================================================
-- 9. RUNTIME ROLE CHECK
-- ============================================================================
SELECT rolname, rolcanlogin, rolbypassrls, rolsuper
FROM pg_roles
WHERE rolname IN ('finops_app_runtime', 'finops_migrator', 'finops_api_login', 'finops_worker_login')
ORDER BY rolname;

-- ============================================================================
-- 10. EXCLUDED TABLES SHOULD BE EMPTY
-- ============================================================================
SELECT 'app_users' AS table_name, count(*) AS rows FROM app_users
UNION ALL SELECT 'app_user_sessions', count(*) FROM app_user_sessions
UNION ALL SELECT 'customer_active_sessions', count(*) FROM customer_active_sessions
UNION ALL SELECT 'billing_approval_tokens', count(*) FROM billing_approval_tokens
UNION ALL SELECT 'microsoft_oauth_states', count(*) FROM microsoft_oauth_states
UNION ALL SELECT 'notification_events', count(*) FROM notification_events
UNION ALL SELECT 'notification_delivery_attempts', count(*) FROM notification_delivery_attempts
UNION ALL SELECT 'notification_device_subscriptions', count(*) FROM notification_device_subscriptions
UNION ALL SELECT 'notification_preferences', count(*) FROM notification_preferences
UNION ALL SELECT 'finops_ingestion_jobs', count(*) FROM finops_ingestion_jobs
UNION ALL SELECT 'finops_ingestion_batches', count(*) FROM finops_ingestion_batches
UNION ALL SELECT 'finops_refresh_history', count(*) FROM finops_refresh_history
ORDER BY table_name;
