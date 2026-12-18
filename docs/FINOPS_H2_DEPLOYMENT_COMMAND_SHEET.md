# Phase 05.8-H.2 deployment command sheet (exact, sanitized)

18 Dec 2026 · branch `feat/databricks-integration` · all commands are PowerShell 5.1 from `backend/`.
Nothing here has been executed against a live or shared database. Replace every `<...>` placeholder.
Secrets come from Key Vault / the release pipeline, never from a file in the repo and never echoed to a log.
Run migrations and the tenant migration **only** with the `finops_migrator` (admin/owner) identity in
`MIGRATION_DATABASE_URL`; the API/worker `DATABASE_URL` login must never be used for these.

Order: **0 backup → 0a verify backup → 1 roles → 2 migrate 0032/0033 → 3 validate runtime role → 4 tenant migration (analyze→plan→dry-run→apply→verify) → 5 worker**.
Stop the ingestion worker for the whole window. Abort on any reconciliation drift (even 1e-18).

## Two required environment settings (else real users see no Databricks data / cannot sign in)

```powershell
# 1. Maps deployment Databricks workspaces/connections to their owning tenant (D2). Without it,
#    resolve_authorized_connection has no owner for shared deployment connections.
$env:ORGANIZATION_CONNECTION_TENANTS_JSON = '{"databricks-finops-dev":"bizmetric","databricks-azure-dev":"bizmetric"}'

# 2. The ONLY service-principal identities allowed to sign in via POST /auth/connect (D1).
#    Unlisted SPs get 403 SERVICE_PRINCIPAL_NOT_PROVISIONED. Machine identities may never be FinOpsAdmin.
$env:SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON = '[{"tenant_id":"<entra-tenant-guid>","client_id":"<sp-app-id>","organization":"bizmetric","roles":["FinOpsAnalyst"]}]'
```

In Azure these are App Settings (app) and pipeline variables (migration), not files.

## 0. Backup (mandatory) and 0a. verify the backup

```powershell
$stamp = Get-Date -Format "yyyyMMdd-HHmm"
$env:PGPASSWORD = "<admin-password-from-vault>"
pg_dump -h <host> -U finops_migrator -d cloud_recommender -Fc -f "cloud_recommender_pre_h2_$stamp.dump"
# Verify the dump is readable and lists the expected tables before trusting it:
pg_restore --list "cloud_recommender_pre_h2_$stamp.dump" | Select-String "billing_usage_records","cloud_connections"
Remove-Item Env:\PGPASSWORD
```

Keep the dump until verification and business sign-off are complete.

## 1. Provision roles (once; as a superuser/server-admin). See docs/FINOPS_RUNTIME_DB_SECURITY.md for the full block.

```sql
CREATE ROLE finops_migrator    LOGIN PASSWORD '<vault>' NOSUPERUSER NOBYPASSRLS NOCREATEROLE;
CREATE ROLE finops_app_runtime NOLOGIN  NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB;
CREATE ROLE finops_api_login    LOGIN PASSWORD '<vault>' NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB INHERIT IN ROLE finops_app_runtime;
CREATE ROLE finops_worker_login LOGIN PASSWORD '<vault>' NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB INHERIT IN ROLE finops_app_runtime;
```

## 2. Apply migrations 0032 and 0033 (as finops_migrator only)

```powershell
$env:MIGRATION_DATABASE_URL = "postgresql+asyncpg://finops_migrator:<vault>@<host>:5432/cloud_recommender"
$env:MIGRATION_DB_SSL_MODE  = "verify-full"
& .\.venv\Scripts\python.exe -m alembic current          # expect 2026_12_17_0031 beforehand
& .\.venv\Scripts\python.exe -m alembic upgrade 2026_12_17_0033
& .\.venv\Scripts\python.exe -m alembic current          # expect 2026_12_17_0033
```

Migrations 0032/0033 enable and FORCE RLS, create the SECURITY DEFINER helpers and the
`definer_owner_access` policy, and grant the runtime role only its DML + EXECUTE. Re-runs are no-ops.

## 3. Validate the restricted runtime identity (fail-closed; do this from the hosted runtime)

```powershell
# As the API/worker login — must pass before serving traffic. Exits non-zero and refuses startup if the
# login (or any role it can reach) is SUPERUSER / BYPASSRLS / CREATEROLE / a pg_*_all_data member,
# is not a member of finops_app_runtime, or the effective role is not finops_app_runtime.
$env:DATABASE_URL = "postgresql+asyncpg://finops_api_login:<vault>@<host>:5432/cloud_recommender"
$env:DB_ENFORCE_RUNTIME_ROLE = "1"; $env:DB_RUNTIME_ROLE = "finops_app_runtime"
& .\.venv\Scripts\python.exe -c "import asyncio; from cloud_recommender.db.session import validate_runtime_db_identity; asyncio.run(validate_runtime_db_identity())"
```

(The API `main.lifespan` and the worker run this automatically on startup and refuse to serve if it fails.)

## 4. Tenant data migration (full detail + abort criteria: docs/TENANT_DATA_MIGRATION_RUNBOOK.md)

```powershell
# All steps use MIGRATION_DATABASE_URL (finops_migrator). analyze + plan are read-only; dry-run rolls back.
$M = ".\scripts\tenant_migration\migrate_default_tenant.py"
& .\.venv\Scripts\python.exe $M analyze --report ..\h2\analyze.json
& .\.venv\Scripts\python.exe $M plan --resolve 2250283018608626=bizmetric --out ..\h2\plan.json   # owner decision: see report
& .\.venv\Scripts\python.exe $M dry-run --plan ..\h2\plan.json --report ..\h2\dry_run.json
# Only after sign-off, with the SHA-256 the plan prints:
& .\.venv\Scripts\python.exe $M apply  --plan ..\h2\plan.json --confirm <plan_sha256> --audit-dir ..\h2\audit --report ..\h2\apply.json
& .\.venv\Scripts\python.exe $M verify --plan ..\h2\plan.json --expect applied --report ..\h2\verify.json
```

### Rollback (if verify FAILs or sign-off is withdrawn)

```powershell
& .\.venv\Scripts\python.exe $M rollback --plan ..\h2\plan.json --confirm <plan_sha256> --audit-dir ..\h2\audit --report ..\h2\rollback.json
& .\.venv\Scripts\python.exe $M verify   --plan ..\h2\plan.json --expect pending
# Ultimate fallback: restore the dump from step 0 into a fresh database and repoint DATABASE_URL.
```

## 5. Independent worker startup and health verification

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://finops_worker_login:<vault>@<host>:5432/cloud_recommender"
$env:DB_ENFORCE_RUNTIME_ROLE = "1"
# Starts the advisory-lock single scheduler (per-tenant RLS, presence-gated). Refuses startup (exit 2,
# logs finops_worker_startup_refused without the DSN) if the runtime identity check fails.
& .\.venv\Scripts\python.exe -m cloud_recommender.workers.finops_worker --host 127.0.0.1 --port 8089

# Health (from another shell; bind loopback only in production):
Invoke-RestMethod http://127.0.0.1:8089/healthz   # 200 when running and last tick fresh, else 503
Invoke-RestMethod http://127.0.0.1:8089/readyz     # 200 after the first completed tick
```

See `docs/WORKER_DEPLOYMENT.md` for the full env table, probes and log events.
