# R12: Azure PostgreSQL Database Compatibility

**Commit:** `c799bf8` on `fix/azure-postgres-runtime-compatibility`
**Alembic head:** `2026_12_22_0034`
**Date:** 22 December 2026
**Status:** Code complete, 42/42 integration tests passed, pending deployment authorization

## Problem

The Azure PostgreSQL Flexible Server login `unifiedcloudfinops_rw` has `NOSUPERUSER NOBYPASSRLS NOCREATEROLE`. The earlier architecture required a `finops_app_runtime` group role created at migration time, which fails silently on Azure because `NOCREATEROLE` prevents `CREATE ROLE`.

An intermediate fix used a `definer_bypass` session variable policy, but this was insecure: any SQL session can `SET app.definer_bypass = 'active'` and bypass tenant RLS on 6 tables.

## Architecture: Non-Owner API Login

The corrected architecture separates the migration identity from the runtime identity:

| Role | Purpose | Owns tables? | Used by |
|------|---------|-------------|---------|
| `unifiedcloudfinops_rw` | Schema owner, runs migrations | Yes (73 tables) | Alembic only |
| `finops_api` (new) | Application runtime | No | FastAPI app |

**Why separation is necessary:** PostgreSQL FORCE ROW LEVEL SECURITY applies to the table owner only through explicit policies. The `definer_owner_access` policy on 6 DEFINER-affected tables checks `current_user = table_owner`. When the application connects as a non-owner login, this policy never matches during normal queries, so tenant RLS is enforced. SECURITY DEFINER functions run as the function owner (= table owner), so they can access rows across tenants for cross-tenant operations (session lookup, OAuth consume, notification outbox, tenant scheduling).

### Security Properties

1. **Tenant isolation enforced**: Non-owner API login subject to `tenant_isolation_policy` on all 56 RLS tables
2. **DEFINER functions restricted**: EXECUTE revoked from PUBLIC; granted only to provisioned API logins
3. **Caller-controlled variables ineffective**: `SET app.definer_bypass = 'active'` has no effect -- the policy checks `current_user`, not a session variable
4. **Owner bypasses only via DEFINER functions**: The table owner can bypass RLS (inherent PostgreSQL behavior), but the application never connects as the owner

### DEFINER-Affected Tables (6)

| Table | Tenant column | DEFINER function |
|-------|--------------|-----------------|
| `app_user_sessions` | `split_part(owner_key, ':', 1)` | `finops_app_session_lookup` |
| `microsoft_oauth_states` | `split_part(owner_key, ':', 1)` | `finops_consume_oauth_state` |
| `notification_events` | `split_part(owner_key, ':', 1)` | `finops_claim_notification_outbox` |
| `notification_device_subscriptions` | `split_part(owner_key, ':', 1)` | `finops_revoke_push_endpoint_elsewhere` |
| `customer_refresh_settings` | `tenant_id` | `finops_schedulable_tenants` |
| `finops_ingestion_jobs` | `tenant_id` | `finops_schedulable_tenants` |

## Minimum DBA Action

Two SQL statements executed by an admin or the schema owner:

```sql
-- 1. Create the non-owner API login
CREATE ROLE finops_api LOGIN PASSWORD '<secure-password>'
  NOSUPERUSER NOBYPASSRLS NOCREATEROLE;

-- 2. Grant table/sequence/function access
SELECT finops_grant_api_access('finops_api');
```

`finops_grant_api_access(text)` is a SECURITY DEFINER provisioning helper created by migration 0034. It grants:
- `USAGE ON SCHEMA public`
- `SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public`
- `USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public`
- `EXECUTE` on all 5 SECURITY DEFINER functions

## Application Configuration

```env
DB_IDENTITY_MODE=direct_restricted
DATABASE_URL=postgresql+asyncpg://finops_api:<password>@pgdb-digitalasset.postgres.database.azure.com:5432/unifiedcloudfinops?sslmode=require
```

The `direct_restricted` mode:
- Does NOT use `SET ROLE` (no group role needed)
- Validates at startup that the login is `NOSUPERUSER NOBYPASSRLS`
- Rejects the login if it owns any tables with `definer_owner_access` policies
- Sets `app.current_tenant_id` per request for tenant isolation

## Migration Procedure

1. Run migrations as the schema owner: `DATABASE_URL=...unifiedcloudfinops_rw... alembic upgrade head`
2. Create the API login (one-time DBA action above)
3. Configure the application with the API login's `DATABASE_URL`
4. Start the application

## Previous Rehearsal Test Failure Explained

The `finops_app_runtime_absent` test failed during local rehearsal because the local PostgreSQL superuser has `CREATEROLE`, so migration 0027 successfully creates the `finops_app_runtime` role. On Azure (`NOCREATEROLE`), the CREATE ROLE fails silently via the exception handler in migration 0027. This is expected behavior -- the runtime role is optional in `direct_restricted` mode.

## Integration Test Evidence

42/42 tests passed with disposable database:
- Schema owner: NOCREATEROLE (simulating Azure)
- API login: non-owner, NOBYPASSRLS
- Two synthetic tenants across all 6 DEFINER-affected tables
- All 5 SECURITY DEFINER functions verified cross-tenant
- Caller-controlled `app.definer_bypass` proven ineffective
- Fresh migration 0001-0034 and upgrade 0024-0034 verified
- Results: `docs/evidence/r12_security/integration_test_results.json`

## Commits on This Branch

| Commit | Description |
|--------|-------------|
| `6eccd04` | Dual-mode database identity (runtime_role / direct_restricted) |
| `4fcb30d` | Harden direct_restricted to reject table-owning logins |
| `0db1849` | Eliminate mandatory finops_app_runtime (broken definer_bypass) |
| `c799bf8` | Replace caller-controlled variable with non-owner login architecture |
| `3874acd` | Add R12 security integration test evidence and updated deployment guide |
