# Runbook: migrating historical Databricks data off the `default` tenant

This runbook is for the database owner who applies Phase 05.8-H.2 to a real database. Run each step yourself, as the migration identity. The tool is `backend/scripts/tenant_migration/migrate_default_tenant.py`. It is an operational tool, not an Alembic revision.

## Why

Historical Databricks financial data is stored under `tenant_id='default'`, but enforced runtime RLS shows each user only rows of their own tenant: the Entra `tid` or the app-user organization, which equals `cloud_connections.owner_tid`. Until this data is moved, real tenants cannot see it. The tool moves it to the tenant that owns it.

Ownership is never hardcoded. It comes from verified relationships:

- **Connection id first.** If a row's `connection_id` matches a Databricks connection (its row id or `integration_config.connection_id`), the row goes to that connection's `owner_tid`. The connection must also claim the row's workspace.
- **Otherwise the workspace.** Each workspace goes to the tenant of the non-archived Databricks connection that claims it. A connection claims a workspace through `scope_id`, `integration_config.workspace_id` or the `adb-<id>` part of its workspace URL.
- **Price rows** follow their `account_id`, or their cloud when the account id is NULL, to the billed workspaces.

A workspace claimed by more than one tenant is **ambiguous**. It stays `default` unless you pass `--resolve WORKSPACE=TENANT`, and the tenant you name must be one of the claimants. Rows nobody claims are **unmapped** and stay `default`. The tool reports both, with full-precision sums.

## Scope

**Migrated tables** (only rows where `tenant_id='default'`):

- `billing_usage_records`
- `finops_daily_cost_rollups`
- `billing_price_records`
- all `databricks_*` tenant tables
- `finops_alert_events`, `finops_resource_history`, `finops_ingestion_jobs` and `finops_ingestion_batches`
- `finops_refresh_history`
- `workload_owner_mappings` and `workload_permission_findings`

**Not migrated (reported only):**

| Tables | Reason |
|---|---|
| Native `aws_*` tables | Not Databricks data. Current inventory already lives under the owner tenant. Archive, purge or migrate them as a separate decision. |
| `access_requests` | Approval-link flow |
| Notification outbox tables | Outbox state, not financial data |
| Presence, settings and connection audit tables | Already tenant-stamped |

Any unknown table that has a `tenant_id` column is listed as `UNCLASSIFIED`. Review it before you apply.

## Prerequisites

1. Alembic is at head (0032 or later) on the target database, applied by the migration identity, with forced RLS in place.
2. The migration identity is the schema owner (`finops_migrator`) or a SUPERUSER/BYPASSRLS administrator.
   - The tool refuses the `finops_app_runtime` role and any login that is a member of it.
   - It never reads `DATABASE_URL`. It uses only `--dsn` or `MIGRATION_DATABASE_URL`.
   - In owner mode (not BYPASSRLS), forced RLS is suspended with `ALTER TABLE … NO FORCE ROW LEVEL SECURITY` inside the migration transaction only, and restored and checked before commit. A failure or rollback restores it automatically.
3. Python environment: `backend/.venv` (asyncpg). For TLS, set `MIGRATION_DB_SSL_MODE=verify-full` (or `require` / `verify-ca`).
4. A maintenance window. `apply` and `rollback` take `SHARE ROW EXCLUSIVE` locks on the affected tables, which block writes but not reads, and a `SHARE` lock on `cloud_connections`. Stop the ingestion worker during the window.

## 0. Backup (mandatory)

```powershell
pg_dump -h <host> -U <admin> -d cloud_recommender -Fc -f cloud_recommender_pre_h2_<date>.dump
```

Keep the dump until verification and a business sign-off are complete. It is the ultimate rollback.

## 1. Analyze (read-only)

```powershell
cd backend
$env:MIGRATION_DATABASE_URL = "<from vault>"   # never paste into tickets or logs
& .\.venv\Scripts\python.exe scripts\tenant_migration\migrate_default_tenant.py analyze --report ..\h2\analyze.json
```

**Expected output:** a summary per workspace (`mapped` / `ambiguous` / `unmapped`), and per table the `default` row count, the moves per tenant and the retained groups. With a superuser or BYPASSRLS identity, the analysis runs in a READ ONLY transaction. Review `ownership.workspaces[*].claimants` (owner tenant, creation date, status, app-user organization) for every ambiguous workspace and decide the owner.

## 2. Plan (read-only)

```powershell
& .\.venv\Scripts\python.exe scripts\tenant_migration\migrate_default_tenant.py plan `
    --resolve <WORKSPACE_ID>=<TENANT> --resolution-note "<who decided, why>" `
    --out ..\h2\plan.json --report ..\h2\plan_summary.json
```

This writes two files:

- `plan.json`: ownership evidence, per-table moves with `row_count`, `pk_digest` and full-precision `sums` of every numeric column, retained rows, table totals, and the financial report.
- `plan.keys.json.gz`: the primary key → previous tenant (`default`) mapping, bound to the plan by SHA-256.

The command prints `plan_sha256`. Record it in the change ticket. Omit `--resolve` to migrate only the unambiguous data.

## 3. Dry-run (executes, then rolls back)

```powershell
& .\.venv\Scripts\python.exe scripts\tenant_migration\migrate_default_tenant.py dry-run --plan ..\h2\plan.json --report ..\h2\dry_run.json
```

**Expected:** `"result": "DRY-RUN OK (rolled back)"`. The report holds `pre` and `post` snapshots. Per-table totals must be identical, and the per-tenant totals in `post` must sum exactly to the `pre` totals.

## 4. Apply

```powershell
& .\.venv\Scripts\python.exe scripts\tenant_migration\migrate_default_tenant.py apply `
    --plan ..\h2\plan.json --confirm <plan_sha256> --audit-dir ..\h2\audit --report ..\h2\apply.json
```

Apply runs as one serializable transaction:

1. Locks the affected tables.
2. Checks the state of every planned move.
3. Re-derives the whole plan live and requires it to equal the saved plan: same ownership, same rows (by primary-key digest), same sums.
4. Updates only the planned primary keys that are still `default`.
5. Checks each moved set's sums and the unchanged table totals.
6. Commits.

An audit file `audit_apply_<utc>_<sha12>.json` is written each time.

| Situation | Result |
|---|---|
| Normal | `"result": "APPLIED"` |
| Already applied | `NO-OP (already applied)`. It is safe to re-run. |

## 5. Verify

```powershell
& .\.venv\Scripts\python.exe scripts\tenant_migration\migrate_default_tenant.py verify --plan ..\h2\plan.json --expect applied --report ..\h2\verify.json
```

**Expected:** `"result": "PASS"` and `"state": "applied"`. The report also confirms:

- table totals match the plan
- moved rows' sums match the plan
- `per_tenant` totals and the `financial_report` (per cloud and currency, full precision plus a HALF_UP display value)

The exit code is 2 on FAIL.

Optional visibility check through the application session layer, as a restricted login:

```powershell
& .\.venv\Scripts\python.exe scripts\tenant_migration\restricted_visibility_check.py --plan ..\h2\plan.json `
    --login-dsn "<finops_api_login DSN from vault>" --report ..\h2\visibility.json
```

On a non-production copy you can use `--create-temp-login` instead. It creates a temporary member of `finops_app_runtime` and drops it afterwards.

## Abort criteria (do not apply; investigate)

- `analyze` lists `UNCLASSIFIED` tables, an unexpected ambiguity, or a claimant tenant that is not a real customer tenant (for example `local`).
- The dry-run fails or the reconciliation differs, even by 1e-18.
- `apply` reports `does not match the plan` or `inconsistent` move states. New `default` rows appeared, a connection changed, or rows were edited. Stop the writers and re-run `plan`.
- A lock timeout (15 s). Writers are still active.
- `verify` returns FAIL after apply. Roll back (below) and investigate.

## Rollback

```powershell
& .\.venv\Scripts\python.exe scripts\tenant_migration\migrate_default_tenant.py rollback `
    --plan ..\h2\plan.json --confirm <plan_sha256> --audit-dir ..\h2\audit --report ..\h2\rollback.json
& .\.venv\Scripts\python.exe scripts\tenant_migration\migrate_default_tenant.py verify --plan ..\h2\plan.json --expect pending
```

- **What it does:** returns exactly the planned primary keys from their target tenant to `default`, using the saved key mapping, in one transaction, with the same reconciliation checks.
- **If already rolled back:** it is idempotent and reports `NO-OP`.
- **If the move states are inconsistent:** it refuses, for example after the application deleted or re-tenanted moved rows. Restore from the step-0 backup instead.

## After applying

New ingestion stamps the owning tenant (Phase 05.8-H.2 forward stamping):

- `BillingIngestionService` stamps persisted usage and price rows with the tenant resolved in this order:
  1. an explicit tenant
  2. the transaction's RLS tenant
  3. the single owner of the visible connection claiming the workspace
- `SqlRollupService.refresh_rollups_for_workspace` resolves a missing or `default` tenant the same way.
- `DatabricksIngestionAdapter` refuses jobs owned by `default` (`LEGACY_DEFAULT_TENANT_JOB`) and jobs whose referenced connection belongs to another tenant (`CONNECTION_TENANT_MISMATCH`).

Unresolvable ownership is logged (`tenant_owner_unresolved_legacy_default`) and never guessed.

## Known limitation

`billing_price_records` has a global unique index that does not include the tenant. A rate card can therefore belong to only one tenant. If two tenants share a Databricks account, list prices need a shared catalog design, which is a schema decision.

## Evidence of a rehearsal

`docs/evidence/05_8h2/migration/README.md` covers a full analyze → plan → dry-run → apply → no-op → rollback → re-apply → drift-refusal → visibility rehearsal on a restored copy of the developer database.
