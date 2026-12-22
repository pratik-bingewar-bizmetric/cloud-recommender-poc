# Unified Cloud FinOps Platform --- R11 deployment context

As of 22 December 2026. Handoff for Claude Code. User-approved strategy:
full replacement of approved FinOps business data, not incremental
merge. Production mutations remain gated on recovery, security,
rehearsal and explicit cutover approval.

## Repository and release

-   Windows repo:
    `C:\Users\pratik.bingewar\OneDrive - bizmetric.com\Desktop\Workspace\cloud-recommender-poc`
-   FastAPI/SQLAlchemy/Alembic backend `backend/`; Python
    `backend\.venv\Scripts\python.exe` (verify). React/TS/Vite
    `frontend-vite/`; legacy `frontend/` rollback.
-   Expected branch `feat/react-vite-migration`; verify current branch,
    SHA, dirty state. Historical freeze `v05.9-freeze-rc1` at `0edc381`.
-   Read existing CLAUDE.md, AGENTS.md, deployment docs, scripts and
    actual code. Do not overwrite instructions. Relative frontend
    imports only; no @/ or \~/ aliases, no CSS @import; local
    @font-face.
-   Release directory
    `C:\Users\pratik.bingewar\AppData\Local\FinOps-Releases\R11-20261222-120301`.
    Keep artifacts outside Git, in approved encrypted/access-controlled
    storage.

## Azure production target

  ----------------------------------------------------------------------------------------------------------------------------
  Item                                Value
  ----------------------------------- ----------------------------------------------------------------------------------------
  Tenant                              bizmetric.com; fe82a67c-faa7-4d9a-bbfa-7d25b7047b41

  Subscription                        Microsoft Azure India; 9636348b-8445-4441-94d2-f6191f131721

  Resource group                      rg-unified-cloudfinops-platform

  Web App                             wa-unified-cloud-finops

  Backend URL                         https://wa-unified-cloud-finops-h8dkabdpabbdasam.centralindia-01.azurewebsites.net

  SCM                                 https://wa-unified-cloud-finops-h8dkabdpabbdasam.scm.centralindia-01.azurewebsites.net

  Region/runtime                      Central India; Linux Python 3.12

  Startup                             bash startup.sh

  Port                                8000

  HTTPS only / Always On              true / false

  App Service plan                    DrReaddyAppServicePlan in rg-drreaddy; read forbidden, SKU unknown

  Key Vault                           akv-deaccelerator-dev

  Vault URL                           https://akv-deaccelerator-dev.vault.azure.net/

  System-assigned MI                  5601d77e-a5fb-47d6-a781-d4419cfc6d89

  PostgreSQL host                     pgdb-digitalasset.postgres.database.azure.com:5432

  Database                            unifiedcloudfinops

  Existing DB user                    unifiedcloudfinops_rw
  ----------------------------------------------------------------------------------------------------------------------------

Azure CLI profile
`$env:AZURE_CONFIG_DIR="$env:USERPROFILE\.azure-finops-release"`. Login
and subscription selection verified. Resource discovery for PostgreSQL
returned blank; resource group unknown, backup not verified. Do not
guess or modify shared infrastructure. Corporate TLS: never disable
certificate verification.

## Existing deployment and environment

Dec 22 /health and /health/ready both HTTP 200; DB connected; app auth
enabled; Key Vault configured. Version 0.1.0, environment null, Azure
integration unconfigured, Fabric disabled, LLM mock, pricing
offline_cache. Not evidence of latest release or live integrations.
Latest visible successful OneDeploy Dec 15 06:06 UTC; deployed SHA
unknown.

Verified settings: APP_ENV=production, APP_AUTH_ENABLED=true,
DEBUG=false, ALLOW_CLI_CONNECTIONS=false, CONNECTION_STORE=database,
CONNECTION_KEY_PROVIDER=keyvault,
KEY_VAULT_URL=https://akv-deaccelerator-dev.vault.azure.net/,
CONNECTION_KEY_SECRET_NAME=finops-connection-encryption-key,
DB_SSL_MODE=verify-full, WEBSITES_PORT=8000,
SCM_DO_BUILD_DURING_DEPLOYMENT=true, ENABLE_ORYX_BUILD=true.
CORS_ORIGINS currently backend origin; Central Platform frontend
origin/proxy unknown. APP_BOOTSTRAP_USERNAME and APP_BOOTSTRAP_EMAIL
present; verify code contract without exposing secrets.

Six Key Vault references verified Resolved: \| App setting \| Secret
name \| \|---\|---\| \| DATABASE_URL \| finops-database-url \| \|
SESSION_SECRET \| finops-session-secret \| \| SECRET_KEY \|
finops-secret-key \| \| FINOPS_SIGNING_SECRET \| finops-signing-secret
\| \| APP_BOOTSTRAP_PASSWORD \| finops-bootstrap-admin-password \| \|
GROQ_API_KEY \| finops-groq-api-key \|

Reference syntax
`@Microsoft.KeyVault(SecretUri=https://akv-deaccelerator-dev.vault.azure.net/secrets/<name>/)`.
Vault access-policy mode (RBAC false), MI secret GET verified; personal
LIST denied. Direct SDK retrieval of finops-connection-encryption-key
not verified. Preserve key and secret values. Prior attempted settings
write failed due to az.cmd parsing; subsequent six references resolved.
Do not retry unnecessary writes. Verify actual DATABASE_URL
identity/dialect and restricted runtime mapping securely. Never print
.env, .secrets, passwords, PATs, raw connection rows or secret values.

## Database evidence from Dec 22 terminal

  ----------------------------------------------------------------------------------------------------
  Metric                  Local                   Azure
  ----------------------- ----------------------- ----------------------------------------------------
  Host                    localhost:5432          pgdb-digitalasset.postgres.database.azure.com:5432

  DB                      cloud_recommender       unifiedcloudfinops

  Login                   postgres                unifiedcloudfinops_rw

  Server                  16.15                   18.6

  Alembic                 2026_12_17_0033         2026_12_14_0024

  Public tables           73                      63

  Size                    486 MB                  14 MB

  Connectivity            PASS                    PASS

  TLS                     local defaults          verify-full; TLSv1.3 TLS_AES_256_GCM_SHA384
  ----------------------------------------------------------------------------------------------------

PostgreSQL binaries `C:\Program Files\PostgreSQL\16\bin`;
psql/pg_dump/pg_restore 16.15; service postgresql-x64-16 running.
PostgreSQL 16 pg_dump cannot dump 18.6; local export and compatible SQL
import using psql 16 are possible. No new PostgreSQL server
installation. Docker availability unknown; approved PostgreSQL 18
client/container or verified Azure managed recovery are alternatives.

Azure user owns all 63 listed tables; LOGIN true,
SUPERUSER/CREATEDB/CREATEROLE/BYPASSRLS false. RLS disabled on all 63
listed tables. Role query matching finops% or current_user returned only
unifiedcloudfinops_rw. Schema CREATE and azure_pg_admin membership not
yet checked.

  Table                                               Local     Azure
  ----------------------------------------- --------------- ---------
  billing_usage_records                               80475         0
  billing_price_records                                 680         0
  databricks_ai_invocation_records                        7         7
  databricks_job_snapshots                               10        10
  databricks_compute_snapshots                           21        21
  databricks_optimization_recommendations                18   unknown
  cloud_connections                                       7         2
  app_users                                     2 estimated         1
  app_user_sessions                           116 estimated         5

Other local estimated counts: daily rollups 3832; AWS CloudTrail 813;
AWS historical signals 287; Azure provider billing 231; AWS AI billing
snapshots 52; Azure billing snapshots 13; Azure token telemetry 25;
Databricks job runs 52, tasks 20, checkpoints 3; refresh history 340;
notification events 157; ingestion jobs 17. Exact frozen tenant-scoped
counts required for acceptance.

## Local backup already created

-   `finops_local_full.dump` in release directory above. 11,668,418
    bytes; SHA256
    `2F7C5C8FA22652F9028B2AE2ADFF89041D067E8C2EA5F58130532BEC39282E73`.
-   Dec 22 12:03:25 local; custom gzip archive, 611 TOC entries,
    pg_restore --list succeeded. Restore rehearsal pending.
-   Contains sensitive local data, users, sessions, ACLs, functions and
    RLS policies. NOT a production import artifact. Verify hash; do not
    upload or blindly restore.
-   Azure recovery backup unverified; no destructive operation until
    recoverable checkpoint and approved rollback. PITR is server-level;
    recover only FinOps DB from separate restored server, never roll
    back shared server in place.

## Migration chain and critical security blocker

Nine pending revisions, verified from Alembic history: -
2026_12_16_0025: architecture v4 tenant RLS, queue, batch staging,
resource history, alerts. - 2026_12_16_0026: charge ownership/source
identity backfill, unique index, runtime role. - 2026_12_16_0027:
runtime roles, sequence grants, 11-table fail-closed RLS. -
2026_12_16_0028: performance rollups, composite index, RLS. -
2026_12_17_0029: autonomous auth, capabilities, lifecycle audit. -
2026_12_17_0030: customer refresh settings/history. - 2026_12_17_0031:
active-session presence, ACTIVE_SESSION_ONLY. - 2026_12_17_0032: RLS
completion, scheduler tenant directory. - 2026_12_17_0033: remaining
RLS, narrow SECURITY DEFINER paths.

Actual 0026 and 0027 code catches
`EXCEPTION WHEN insufficient_privilege THEN NULL` in role/grant blocks.
0026 creates finops_app_runtime if absent; 0027 creates or alters it and
grants table/sequence/default privileges. Migration success can silently
omit security grants. 0027 policy requires app.current_tenant_id when
app.require_tenant_context=on, otherwise legacy default fallback.
Inspect final policies and all migrations, especially forced RLS and
SECURITY DEFINER ownership. Expected design: separate migration/schema
owner (finops_migrator referenced in 0033), restricted API and worker
logins, finops_app_runtime NOLOGIN/NOSUPERUSER/NOBYPASSRLS group. Actual
login names, env variables, role membership and grants must come from
repo. DBA must approve server-wide role provisioning, scoped to target
DB. Never grant app logins superuser/BYPASSRLS/CREATEROLE or disable
RLS. Rehearse with equivalent non-superuser ownership; verify grants,
function ownership, fail-closed behavior and tenant isolation.

## Historical financial reference (not new measurement)

  ---------------------------------------------------------------------------
  Workspace                        Rows                DBU      Estimated USD
  ------------------ ------------------ ------------------ ------------------
  AWS Databricks                  33507           24108.35            3562.22
  2250283018608626                                         

  Azure Databricks                46968         23680.9989            7556.25
  642006393507276                                          

  Combined                        80475               keep           11118.48
                                            unit/workspace     full-precision
                                                  separate            rounded
  ---------------------------------------------------------------------------

AWS dates Jun 15--Dec 15 2026; Azure Jan 13 2025--Dec 16 2026. Different
periods. Prior 4008 AWS and 1305 Azure free-tier records, zero unpriced
paid records; 680 price rows. Recalculate from frozen source using
Decimal, effective promo/list/default price, currency and usage-unit
separation, confirmed free zero vs missing price null. Native AWS prior
USD 67.956745 and 55,619,819 tokens; native cloud and Databricks metrics
separate. Historical tenant migration consolidated Databricks data under
bizmetric with residual default zero at that time; verify current tenant
scope.

## Previous R10 deployment reference

Scratch directory
`C:\Users\pratik.bingewar\.gemini\antigravity\brain\5bfaa1c0-5836-4702-8a7c-7610234b6dfe\scratch`. -
`resume_prod_import_r10.ps1`: prior sanitized SQL import, single
transaction, empty-target preflight. Do not rerun. - Prior sanitized SQL
SHA256
`DE8F94B8C9C6A8B6E2A41F794DF280FEEE3B33282870E0E6BB78DE192CA4AE48`;
locate actual filename from script. - `windows_trust_bundle.pem`:
exists, used successfully with PostgreSQL verify-full Dec 22; confirm
approved for continued use. - Prior ZIP finops-backend-main.zip SHA256
`BCC38B2B26C7AD498D642B1FBD0471A3A12D7C19F2DBBD441AA10C51236C5878`; do
not reuse. - R10 imported native AWS/Azure and operational Databricks
history, not current 80475 billing usage records. Target now has users
and sessions. Prior Oryx build succeeded; startup missing-file and
readiness 503 later resolved. No verified PITR rehearsal evidence here.

## R11 replacement contract

Audit all 73 tables: classify REPLACE_BUSINESS, REBUILD,
PRESERVE_PRODUCTION, RESET_RUNTIME, EXCLUDE. Explicit table/column
allowlist, tenant filters, foreign-key order and identity mapping.
Replace approved historical billing, prices, telemetry,
resource/job/compute history and recommendations. Rebuild rollups;
reconcile checkpoints to coverage. Preserve production users, connection
credentials and audit/identity state; sanitize local connection metadata
and map IDs/owner/tenant to production, reauthenticate new connections
securely. Exclude local users/password hashes/sessions/PATs/API
keys/OAuth tokens/test data/paid approvals/leases/pending notification
deliveries; inspect JSON/text fields for secrets and unnecessary PII.
Session invalidation only with agreed maintenance impact. Never import
local alembic_version, ACLs or ownership. No blanket DROP DATABASE, DROP
SCHEMA, TRUNCATE CASCADE, trigger disabling or unscoped deletion. Use
explicit scoped staging/transactional replacement, validate before
commit, rollback on mismatch. Freeze source snapshot; pause target
writers; rehearse twice in approved isolated DB.

## Execution gates

1.  Read-only repo/Git/config and database preflight; verify local
    archive hash and target inventory.
2.  Verify approved Azure recovery checkpoint and database-specific
    rollback; compatible pg_dump 18 backup or approved PITR. Restore
    rehearsal required before destructive cutover.
3.  DBA-approved roles/ownership/runtime identities; rehearse 0024→0033
    and verify security, old/new API compatibility and rollback.
4.  Generate sanitized export and replacement scripts; frozen source
    financial baseline; rehearse repeatability.
5.  Explicit cutover approval and maintenance window; pause Web App,
    worker and other writers.
6.  Migrate, verify revision/security, replace business data
    transactionally, reconcile.
7.  Build fresh backend ZIP from reviewed SHA; verify actual manifest,
    root layout, LF startup, requirements, resources, entrypoint;
    exclude secrets/.env/.venv/dumps/logs/scratch. Do not reuse old
    Backend.zip.
8.  Approved deployment:
    `az webapp deploy -g rg-unified-cloudfinops-platform -n wa-unified-cloud-finops --src-path <verified_zip> --type zip`.
    Oryx build, startup/logs, health/readiness, authenticated APIs,
    unauthenticated rejection, tenant isolation and financial
    acceptance.
9.  Worker hosting undecided. Local command
    `python -m cloud_recommender.workers.finops_worker`; verify
    supervised separate host, restricted identity, leader/lease,
    ACTIVE_SESSION_ONLY. No recurring paid SQL approval. Do not assume
    Web App starts worker.
10. Frontend same-origin /api proxy, HttpOnly session and CSRF. Central
    Platform origin/proxy/upload format unknown; verify with IT.
    Lint/typecheck/tests/build/browser acceptance. Reviewed PR/main
    merge only after approval; deployed content must match merged
    release.

## Immediate Claude Code tasks and outputs

Read actual startup.sh, alembic/env.py, nine migrations, config,
secret-store/session code, role-provisioning scripts and docs. Check
current Git SHA, dirty state, package manifest. Read-only verify target
permissions, counts, tenant distribution and FK dependencies. Check
Docker availability without pulling images. Determine shortest IT
request for backup and roles. Produce PASS/FAIL/BLOCKED report and next
commands.

Create in existing release directory: R11_PREFLIGHT.md;
R11_TABLE_CLASSIFICATION.csv; R11_RECOVERY_AND_ROLE_PLAN.md;
R11_MIGRATION_PLAN.md; R11_EXPORT_SANITIZED.py; R11_REPLACE.sql (or
equivalent reviewed script); R11_RECONCILE.ps1;
R11_BACKEND_PACKAGE_PLAN.md; R11_RUNBOOK.md; R11_RELEASE_MANIFEST.json
(hashes and source SHA). Generate executable scripts only after
inspecting schema, with safe defaults and target guards. Do not execute
production writes.

PowerShell initialization:

``` powershell
$repo = "$env:USERPROFILE\OneDrive - bizmetric.com\Desktop\Workspace\cloud-recommender-poc"
$release = "$env:LOCALAPPDATA\FinOps-Releases\R11-20261222-120301"
$env:Path = "C:\Program Files\PostgreSQL\16\bin;$env:Path"
$env:AZURE_CONFIG_DIR = "$env:USERPROFILE\.azure-finops-release"
$dbHost = "pgdb-digitalasset.postgres.database.azure.com"
$dbName = "unifiedcloudfinops"
$dbUser = "unifiedcloudfinops_rw"
$rg = "rg-unified-cloudfinops-platform"
$app = "wa-unified-cloud-finops"
$caPath = "$env:USERPROFILE\.gemini\antigravity\brain\5bfaa1c0-5836-4702-8a7c-7610234b6dfe\scratch\windows_trust_bundle.pem"
Set-Location $repo
git status --short
git branch --show-current
git log -1 --oneline
Get-FileHash "$release\finops_local_full.dump" -Algorithm SHA256
```

For Azure psql use PGSSLMODE=verify-full and PGSSLROOTCERT=approved CA
path, -W secure prompt. Clear Azure SSL variables before local commands
as appropriate. Never put passwords in command lines/history.

## Authorization boundary

Read-only inspection and local artifact generation allowed. Approved
isolated rehearsal only. No production migration, deletion/import,
role/permission changes, secret changes, Azure deployment/provisioning,
paid SQL/inference, Git push or merge until user approves corresponding
plan. Do not claim any unverified action succeeded. Report blockers
explicitly. This handoff is based on user-provided terminal outputs and
prior deployment history, not direct inspection of the laptop or Azure
resources by ChatGPT.
