# R12 Database Deployment Guide

**Release:** R12-4fcb30d | **Branch:** `fix/azure-postgres-runtime-compatibility` | **Date:** 2026-12-22

## Overview

Replace existing Azure POC application tables with fresh schema (migrations 0001–0033) and approved local business data. Cloud connection credentials are NULLed during export and must be re-established through the application UI after migration.

**Azure Target:**
- Server: `pgdb-digitalasset.postgres.database.azure.com`
- Database: `unifiedcloudfinops`
- Login: `unifiedcloudfinops_rw`
- Current revision: `2026_12_11_0024` → Target: `2026_12_22_0034`

**Data scope:** 31 tables, ~86,500 rows of business data (billing, cloud connections, monitoring, Databricks).

## Prerequisites

### Tools
- PostgreSQL 15+ client tools (`psql`, `pg_dump`) in PATH
- Python 3.12 with backend venv (`backend\.venv\`)
- PowerShell 5.1

### Access
- Azure PostgreSQL credentials for `unifiedcloudfinops_rw`
- Local PostgreSQL with `cloud_recommender` database at revision `2026_12_17_0033`

### Environment Variables
```powershell
$env:AZURE_DB_HOST     = 'pgdb-digitalasset.postgres.database.azure.com'
$env:AZURE_DB_NAME     = 'unifiedcloudfinops'
$env:AZURE_DB_USER     = 'unifiedcloudfinops_rw'
$env:AZURE_DB_PASSWORD = '<from Azure Key Vault>'
$env:LOCAL_DB_HOST     = 'localhost'
$env:LOCAL_DB_NAME     = 'cloud_recommender'
$env:LOCAL_DB_USER     = 'postgres'
$env:LOCAL_DB_PASSWORD = 'postgres'
```

## Pre-flight Checks

1. **Stop the Azure App Service** to prevent application writes during migration:
   ```powershell
   az webapp stop --name <app-name> --resource-group <rg-name>
   ```

2. **Verify local source database** is at expected revision and has expected data:
   ```powershell
   $env:PGPASSWORD = 'postgres'
   psql -h localhost -d cloud_recommender -U postgres -c "SELECT version_num FROM alembic_version"
   # Expected: 2026_12_17_0033
   psql -h localhost -d cloud_recommender -U postgres -c "SELECT count(*), SUM(effective_cost) FROM billing_usage_records"
   # Expected: ~80,000+ rows, SUM ~ $11,118.48
   ```

3. **Verify Azure connectivity**:
   ```powershell
   $env:PGPASSWORD = $env:AZURE_DB_PASSWORD
   psql -h $env:AZURE_DB_HOST -d $env:AZURE_DB_NAME -U $env:AZURE_DB_USER "sslmode=require" -c "SELECT version_num FROM alembic_version"
   # Expected: 2026_12_11_0024
   ```

## Execution

### Option A: Automated (Recommended)

```powershell
# Dry run first (no destructive operations)
.\docs\deployment\R12_DATA_MIGRATION.ps1 -DryRun

# Live execution
.\docs\deployment\R12_DATA_MIGRATION.ps1
```

### Option B: Manual Step-by-Step

#### Step 1: Database Reset

Edit `docs/deployment/R12_DATABASE_RESET.sql` — change the final `ROLLBACK` to `COMMIT`, then execute:

```powershell
$env:PGPASSWORD = $env:AZURE_DB_PASSWORD
psql -h $env:AZURE_DB_HOST -d $env:AZURE_DB_NAME -U $env:AZURE_DB_USER "sslmode=require" -f docs\deployment\R12_DATABASE_RESET.sql
```

This drops all 72 application tables (preserving `alembic_version` empty) and 5 SECURITY DEFINER functions.

#### Step 2: Schema Migration

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://${env:AZURE_DB_USER}:${env:AZURE_DB_PASSWORD}@${env:AZURE_DB_HOST}:5432/${env:AZURE_DB_NAME}?ssl=require"
Push-Location backend
.\.venv\Scripts\python.exe -m alembic upgrade head
Pop-Location
```

This applies migrations 0001–0034, creating all 72 tables, indexes, RLS policies, SECURITY DEFINER functions, and the `finops_app_runtime` role. Migration 0034 replaces `definer_owner_access` policies with `definer_bypass` policies using session variables, eliminating the table-ownership vulnerability in `direct_restricted` mode.

#### Step 3: Data Export (Local)

Export each business data table from local PostgreSQL:

```powershell
$exportDir = "$env:LOCALAPPDATA\FinOps-Releases\R12-4fcb30d\data-export"
New-Item -ItemType Directory -Path $exportDir -Force

$env:PGPASSWORD = 'postgres'
# Regular tables (30 tables)
$tables = @('aws_ai_billing_query_periods', 'aws_ai_billing_snapshots', <...all 30...>)
foreach ($t in $tables) {
    pg_dump -h localhost -d cloud_recommender -U postgres --data-only --inserts --column-inserts --table "public.$t" --no-owner --no-privileges --file "$exportDir\$t.sql"
}

# cloud_connections (credential-safe)
psql -h localhost -d cloud_recommender -U postgres -c "COPY (SELECT id, owner_tid, owner_oid, provider, auth_method, name, scope_id, integration_config, status, created_at, updated_at, credential_version, disabled_at, NULL::bytea AS secret_ciphertext, NULL::text AS secret_kid, NULL::text AS credential_client_id, NULL::text AS credential_tenant_id FROM cloud_connections ORDER BY name) TO STDOUT WITH (FORMAT csv, HEADER true)" > "$exportDir\cloud_connections.csv"
```

#### Step 4: Data Import (Azure)

```powershell
$env:PGPASSWORD = $env:AZURE_DB_PASSWORD
foreach ($t in $tables) {
    psql -h $env:AZURE_DB_HOST -d $env:AZURE_DB_NAME -U $env:AZURE_DB_USER "sslmode=require" -f "$exportDir\$t.sql"
}
# Import cloud_connections INSERT statements
psql -h $env:AZURE_DB_HOST -d $env:AZURE_DB_NAME -U $env:AZURE_DB_USER "sslmode=require" -f "$exportDir\cloud_connections.sql"
```

#### Step 5: Validation

```powershell
psql -h $env:AZURE_DB_HOST -d $env:AZURE_DB_NAME -U $env:AZURE_DB_USER "sslmode=require" -f docs\deployment\R12_DATABASE_VALIDATION.sql
```

Review all 10 validation checks. Expected results:
- Alembic revision: `2026_12_17_0033`
- Table count: 73
- RLS policies: 62
- SECURITY DEFINER functions: 5
- `billing_usage_records` SUM(effective_cost) ≈ $11,118.48
- All cloud_connections credential columns: NULL

## Post-Migration Actions

1. **Grant runtime role** (if switching to `runtime_role` identity mode):
   ```sql
   GRANT finops_app_runtime TO unifiedcloudfinops_rw;
   ```

2. **Set application configuration** in Azure App Service:
   ```
   DB_IDENTITY_MODE=direct_restricted
   ORGANIZATION_CONNECTION_TENANTS_JSON=<tenant config>
   SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON=<identity config>
   ```

3. **Restart Azure App Service**:
   ```powershell
   az webapp start --name <app-name> --resource-group <rg-name>
   ```

4. **Re-establish cloud connection credentials** through the application UI (all credentials were NULLed during migration).

5. **Verify application startup** — check application logs for successful identity validation.

## Data Exclusions

The following 19 tables are intentionally empty after migration (dev/session data not migrated):

| Category | Tables |
|---|---|
| Auth/Sessions | `app_users`, `app_user_sessions`, `customer_active_sessions`, `billing_approval_tokens`, `microsoft_oauth_states` |
| Notifications | `notification_events`, `notification_delivery_attempts`, `notification_device_subscriptions`, `notification_preferences` |
| Ingestion state | `finops_ingestion_jobs`, `finops_ingestion_batches`, `finops_refresh_history` |
| Access requests | `access_requests`, `access_request_approval_records`, `access_request_delivery_attempts`, `access_request_email_outbox`, `access_request_events`, `access_request_items` |

## Credential Safety

Cloud connections are exported with the following columns set to NULL:
- `secret_ciphertext` (encrypted credential blob)
- `secret_kid` (key identifier)
- `credential_client_id` (service principal client ID)
- `credential_tenant_id` (Azure AD tenant ID)

Connection metadata (provider, auth_method, name, scope_id, status) is preserved. Credentials must be re-established through the application's connection management UI after migration.

## Rollback

If the migration fails partway through:

1. Re-run `R12_DATABASE_RESET.sql` with COMMIT to drop all partially-created tables
2. Run `alembic upgrade 2026_12_11_0024` to restore the original schema version
3. Restore data from the pre-migration state (Azure POC data was declared disposable)

If complete rollback to pre-R12 state is needed, restore from Azure backup (if available) or accept that POC data is lost per the Option A decision.

## Validation Checklist

| Check | Expected | Query |
|---|---|---|
| Alembic revision | `2026_12_22_0034` | `SELECT version_num FROM alembic_version` |
| Table count | 73 | `SELECT count(*) FROM pg_tables WHERE schemaname='public'` |
| RLS policies | 62 | `SELECT count(*) FROM pg_policy ...` |
| SECURITY DEFINER functions | 5 | `SELECT count(*) FROM pg_proc WHERE prosecdef ...` |
| Billing rows | ~80,000+ | `SELECT count(*) FROM billing_usage_records` |
| Financial total | ~$11,118.48 | `SELECT SUM(effective_cost) FROM billing_usage_records` |
| Credential safety | All NULL | `SELECT ... FROM cloud_connections WHERE secret_ciphertext IS NOT NULL` |
| Excluded tables | 0 rows each | Validation SQL check #10 |
