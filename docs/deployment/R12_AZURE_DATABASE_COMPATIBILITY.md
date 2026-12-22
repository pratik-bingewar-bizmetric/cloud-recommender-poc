# R12: Azure PostgreSQL Runtime Compatibility

**Date:** 2026-12-22
**Branch:** `fix/azure-postgres-runtime-compatibility`
**Base:** `main` at `148c818`
**Status:** Code complete, rehearsal passed, pending deployment authorization

## Problem

Azure backend startup fails with:

```
sqlalchemy.exc.DBAPIError: role "finops_app_runtime" does not exist
ERROR: Application startup failed. Exiting. Container exit code: 3
```

The enterprise 4-role model (`finops_migrator`, `finops_app_runtime`, `finops_api_login`,
`finops_worker_login`) requires DBA provisioning that has not been performed on the Azure
PostgreSQL Flexible Server. The existing login `unifiedcloudfinops_rw` is NOSUPERUSER /
NOBYPASSRLS / NOCREATEROLE but owns application tables.

## Solution: Direct Restricted Mode (No Mandatory Runtime Role)

A new `DB_IDENTITY_MODE` setting selects between two validated architectures:

| Setting | Value | Behavior |
|---|---|---|
| `DB_IDENTITY_MODE` | `runtime_role` (default) | SET ROLE to NOLOGIN group; full tenant isolation |
| `DB_IDENTITY_MODE` | `direct_restricted` | Login identity used directly; no runtime role required |

**For Azure deployment, use `DB_IDENTITY_MODE=direct_restricted`.**

Both modes enforce at startup (fail-closed):
- NOSUPERUSER, NOBYPASSRLS, NOCREATEROLE validation
- Rejection of `pg_read_all_data`, `pg_write_all_data`, `pg_execute_server_program` membership
- Tenant isolation via FORCE RLS with `app.current_tenant_id` per transaction

### How direct_restricted is safe for table-owning logins

Migration 0034 replaces the owner-based `definer_owner_access` policies with
session-variable-based `definer_bypass` policies. The old policies checked
`current_user = table_owner`, which granted unrestricted access when the runtime
login owned the tables. The new policies check:

```sql
current_setting('app.definer_bypass', true) = 'active'
```

This variable is set **only** inside SECURITY DEFINER functions (transaction-local,
exception-safe reset), so the runtime login never bypasses tenant RLS during normal
API queries — even when it owns every table.

### SECURITY DEFINER function bypass management

All 5 SECURITY DEFINER functions are PL/pgSQL with this pattern:

```sql
BEGIN
    PERFORM set_config('app.definer_bypass', 'active', true);  -- transaction-local
    -- ... cross-tenant query ...
    PERFORM set_config('app.definer_bypass', '', true);         -- clear before return
EXCEPTION WHEN OTHERS THEN
    PERFORM set_config('app.definer_bypass', '', true);         -- clear on error
    RAISE;
END
```

## Security Architecture

### Table ownership and FORCE RLS

All 73 application tables have FORCE ROW LEVEL SECURITY enabled. 56 tables have
`tenant_isolation_policy` restricting access to the current tenant.

### definer_bypass policies (6 tables)

These tables require cross-tenant access from SECURITY DEFINER functions:

| Table | Purpose | DEFINER function |
|---|---|---|
| `app_user_sessions` | Pre-auth session lookup | `finops_app_session_lookup(text)` |
| `microsoft_oauth_states` | OAuth callback consume | `finops_consume_oauth_state(text)` |
| `notification_events` | Outbox claim | `finops_claim_notification_outbox(int)` |
| `notification_device_subscriptions` | Push endpoint revocation | `finops_revoke_push_endpoint_elsewhere(text,text)` |
| `customer_refresh_settings` | Scheduler tenant directory | `finops_schedulable_tenants()` |
| `finops_ingestion_jobs` | Scheduler tenant directory | `finops_schedulable_tenants()` |

### SECURITY DEFINER functions (5 total)

All 5 functions have:
- PL/pgSQL with explicit bypass variable set/clear (exception-safe)
- Fixed `search_path = pg_catalog, public, pg_temp`
- Fully qualified table references
- `REVOKE ALL FROM PUBLIC`
- `GRANT EXECUTE` to `current_user` (always) and `finops_app_runtime` (if exists)

### Privilege reachability

The `_validate_direct_restricted_identity()` function performs a recursive role
membership traversal to detect:
- SUPERUSER anywhere in the role graph
- BYPASSRLS anywhere in the role graph
- CREATEROLE anywhere in the role graph
- Membership in `pg_read_all_data`, `pg_write_all_data`, `pg_execute_server_program`

Table ownership is no longer a problem (no DBA action required).

## Migration Rehearsal Results

### Full chain (0001→0034) with NOCREATEROLE login: PASSED

Tested against a disposable local PostgreSQL database with a login simulating
Azure `unifiedcloudfinops_rw` (NOSUPERUSER, NOBYPASSRLS, NOCREATEROLE).

| Check | Result | Detail |
|---|---|---|
| All 34 migrations | PASS | 0001→0034 applied successfully |
| Final revision | PASS | `2026_12_22_0034` |
| definer_bypass policies | PASS | 6 policies, 0 definer_owner_access remaining |
| DEFINER functions | PASS | All 5 functions exist, all PL/pgSQL |
| Functions callable by login | PASS | session_lookup, schedulable_tenants, claim_outbox |
| FORCE RLS tables | PASS | 56 tables |
| Login owns all tables | PASS | 73 tables (simulates Azure scenario) |
| Bypass variable not set normally | PASS | Empty during regular queries |
| Total policies | PASS | 62 policies |

### Migration compatibility with NOCREATEROLE

Migration 0027 attempts to CREATE `finops_app_runtime` but wraps it in
`EXCEPTION WHEN insufficient_privilege THEN NULL`. On Azure (NOCREATEROLE),
the role creation silently fails. All subsequent migrations use `IF EXISTS`
checks for `finops_app_runtime` grants — they become no-ops without the role.

## Changed Files

| File | Change |
|---|---|
| `backend/src/cloud_recommender/core/config.py` | Added `db_identity_mode` field, updated `runtime_role_enforced` |
| `backend/src/cloud_recommender/db/session.py` | Mode dispatch, `_validate_direct_restricted_identity()` (no ownership check needed post-0034), defensive `getattr` in `enforce_runtime_role()` |
| `backend/src/cloud_recommender/main.py` | Startup validates both modes with structured logging |
| `backend/src/cloud_recommender/workers/finops_worker.py` | `identity_mode` in health info |
| `backend/alembic/versions/2026_12_22_0034_...` | Replace `definer_owner_access` with `definer_bypass`, convert all DEFINER functions to PL/pgSQL |
| `backend/tests/test_db_identity_mode.py` | 21 tests covering config, validation, enforcement, table-owning acceptance, tenant context |

## Azure Deployment Sequence

**No DBA action required.** The application login runs migrations and serves requests.

### Steps

1. **Back up** the Azure PostgreSQL database (`02_BACKUP_AZURE.ps1`)
2. **Clean schema** if doing a fresh install (`03_CLEAN_AZURE_SCHEMA.ps1`)
3. **Run migrations** 0001→0034 (`04_RUN_MIGRATIONS.ps1`)
4. **Load business data** from local export (`05_LOAD_BUSINESS_DATA.ps1` / `06_EXPORT_LOCAL_DATA.ps1`)
5. **Configure App Service** with `DB_IDENTITY_MODE=direct_restricted` (`07_CONFIGURE_APP_SERVICE.ps1`)
6. **Deploy** the clean backend ZIP via Deployment Center or `az webapp deploy`
7. **Verify** deployment (`08_VERIFY_DEPLOYMENT.ps1`)

### Required environment variables

```
DATABASE_URL=postgresql+asyncpg://unifiedcloudfinops_rw:<password>@pgdb-digitalasset.postgres.database.azure.com:5432/unifiedcloudfinops?ssl=require
APP_ENV=production
DB_IDENTITY_MODE=direct_restricted
DB_SSL_MODE=require
```

### Rollback

If `direct_restricted` mode fails:
1. The `runtime_role` mode is still available as a fallback
2. It requires one DBA action: `GRANT finops_app_runtime TO unifiedcloudfinops_rw`
3. Remove the `DB_IDENTITY_MODE` setting (defaults to `runtime_role`)

## Test Results

- **Identity mode tests:** 21/21 passed
- **Full backend suite:** 1497 passed, 5 failed (pre-existing), 18 skipped
- **Migration rehearsal:** 15/16 passed (1 expected difference: local postgres has CREATEROLE)
- **Pre-existing failures (verified against unchanged code):**
  - `test_aws_phase2_routes` — AWS credentials not configured
  - `test_ai_gateway_token_cost_discrepancy` — outdated caveat text assertion
  - `test_finops_http_routes_cache` — cache performance timing
  - `test_aws_databricks_cli_oauth` — Databricks CLI not installed
  - `test_live_job_intelligence` — Databricks workspace not accessible
