# Phase 05.8-H.2: security, worker, tenant migration — acceptance

18 Dec 2026 · branch `feat/databricks-integration` · HEAD `23b611e` (all work uncommitted; no commit, push or freeze). Continues `docs/FINOPS_PHASE_05_8H1_ACCEPTANCE.md`.

## Results

| Check | Result |
|---|---|
| Backend: one normal pytest process, `-o timeout=300` | **1,461 passed, 6 failed, 13 skipped** (8 m 17 s). All 6 failures were one environment cause: the local `finops-dev` AWS CLI profile's session credentials were expired, so live-AWS tests against real account 435305479688 got 401 (`AwsAuthenticationError`). **Resolved 18 Dec:** the user refreshed the profile; rerunning the three files gives 24/24 (`sts get-caller-identity` → account 435305479688). The 5 genuinely live-coupled AWS tests are now gated `@pytest.mark.live("RUN_LIVE_PROVIDER_TESTS")` (one `test_phase_05_8c` native-AWS profile test; four real-account `test_phase_u4` tests, the two mixed ones split so their benchmark assertions still run by default). No assertions weakened; all pass under the flag with a live session. A default no-flag run therefore skips those 5 (deterministic, no live creds needed). |
| Backend disposable-DB suites (`scripts/run_disposable_db_tests.py`, fresh DB each, dropped after) | p0_postgres 5/5, postgres_integration 8/8, secret_vault_and_store 23/23 |
| Isolated runtime-RLS (H.1 + H.2, own DB) | H.1 7/7, H.2 6/6 |
| Worker real subprocess (`test_phase_05_8h2_worker_subprocess.py`) | 4/4 (+ unit 10/10) |
| Browser acceptance (isolated DB, real API+worker+frontend, fake providers) | 57/57 |
| Frontend | 28 suites, lint, typecheck, production build all pass |

Evidence: `docs/evidence/05_8h2/{authz,migration,worker,browser}/`.

## 1. Decisions D1–D6

| # | Decision | Resolution |
|---|---|---|
| D1 | App auth vs cloud-connector auth | **Resolved.** Cloud authentication (Azure SP, AWS) never grants an application session or role. Only identities in `SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON` may sign in via `POST /auth/connect`; unknown ones get 403 `SERVICE_PRINCIPAL_NOT_PROVISIONED` before any Entra/ARM call. Machine identities can never hold `FinOpsAdmin` (allowed: `FinOpsAnalyst`, or viewer). The session's org and roles come only from the provisioning record. AWS has no app-login path. Password and Entra user login unchanged. |
| D2 | Connection ownership | **Resolved.** New `services/connections/authorization.py` (`resolve_authorized_connection`) enforces tenant + permission before credentials, DB records or caches, across FinOps analytics/KPI/forecast/AI/optimization/anomalies/CSV, Databricks discovery/cost, configuration, ingestion, live Azure, historical billing, CSV/XLSX import, refresh history and trigger. Cross-tenant → 404; missing tenant/role → 403. Same-tenant org sharing supported. Deployment Databricks workspaces need `ORGANIZATION_CONNECTION_TENANTS_JSON`. No `default` fallback for real users. Cache keys bind tenant + connection. |
| D3 | Viewer refresh | **Resolved.** `POST /refresh/trigger` takes `refresh_kind`: `persisted_data` (viewer+, no provider work, bumps version) or `provider_ingestion` (FinOpsAnalyst/Admin only, else 403 `INSUFFICIENT_ROLE_FOR_PROVIDER_REFRESH`, needs a `connection_id`, enqueues with `sql_approved=False`; paid SQL still behind the separate approval gate). |
| D4 | Per-user notification ops | **Resolved (approved 18 Dec).** Notification preferences, read / read-all, device subscribe / delete and the user's own synthetic test are now class `U` (any authenticated user), owner-scoped by the token's tenant + subject (never client input); test delivery stays rate-limited. Org-wide alert policies, if added later, remain FinOpsAdmin-only. Handlers now take an injected DB session (`get_db_session`) so authorization is testable without a real database. |
| D5 | Connection lifecycle role | **Resolved (approved 18 Dec).** `update`, `delete`, `disconnect`, `renew`, `rotate` are class `U` at the gate and enforce `resolve_authorized_connection(MANAGE)` in-handler: the owner of a *personal* connection **or** an organization FinOpsAdmin may act (admin access is scoped to MANAGE only, so it never widens data visibility); organization-shared / deployment / ambiguous connections are FinOpsAdmin-only; a foreign tenant gets 404. The resolved real owner key is used for the store op, so ownership alone never grants unrelated privilege. Connection history/audit lifecycle preserved. |
| D6 | `/connections/migrate-demo-ownership` | **Resolved.** Returns 404 unless `APP_ENV=development` on a non-hosted runtime. |

## 2. Authorization and RLS coverage

- **Six previously unprotected tables** now have forced, fail-closed RLS (migration `2026_12_17_0033`):
  - `app_user_sessions` (pre-auth): read via SECURITY DEFINER `finops_app_session_lookup`.
  - `microsoft_oauth_states` (pre-auth): consumed via `finops_consume_oauth_state`.
  - `notification_events` (cross-tenant worker): claimed via `finops_claim_notification_outbox`, then delivered under per-tenant context.
  - `notification_device_subscriptions` (user-scoped): narrow revoke function for the cross-tenant browser endpoint.
  - `notification_preferences` (user-scoped) and `access_requests` (tenant-scoped): RLS only.
- **SECURITY DEFINER review found and fixed a real P0 bug from H.1:** forced RLS also applies to the table owner, so 0032's `finops_schedulable_tenants()` returned zero rows under a production `NOBYPASSRLS` owner — the H.1 test passed only because it migrated as superuser. 0033 adds a `definer_owner_access` policy true only for the owner role, and this was re-verified under an unprivileged owner. All definer functions have a fixed `search_path`, no PUBLIC execute, execute granted only to the runtime role, and return minimal columns.
- **Other fixes:** notification routes used nonexistent `user.tenant_id`/`user.account_id`; the OAuth callback now writes under the state owner's tenant; H.1's AWS SP precedence now raises on incomplete/placeholder explicit credentials instead of silently using the dev CLI profile.
- Tests: `test_phase_05_8h2_authorization.py` 18/18, `test_phase_05_8h2_runtime_rls.py` 6/6.

## 3. Historical tenant migration (dry-run only; live data untouched)

The developer DB is unchanged: still revision 0031 with 80,475 `default` billing rows. The tool (`backend/scripts/tenant_migration/migrate_default_tenant.py`) was tested only on a restored copy.

- **Ownership mapping (re-derived read-only from the developer DB 18 Dec, nothing hardcoded):** Azure workspace `642006393507276` → `bizmetric`, single claimant connection `1ec77f73-…` ("adb-deaccelerator-dev", azure). **Owner decision needed:** AWS workspace `2250283018608626` is ambiguous — two claimants: `80763f2a-…` ("AWS Databricks FinOps", `owner_tid=bizmetric`, oid `admin`, created 2026-12-15, referenced by all Databricks child rows) and `cbd04ea0-…` ("AWS Databricks P58", `owner_tid=local`, oid `2d5b421d`, created 2026-12-16). **Evidence both resolve to the bizmetric organization:** the first is tenant `bizmetric` directly; the second is under tenant `local` but its owning app user's `organization` is `bizmetric` (an acceptance-test artifact — note "P58" = Phase 05.8). The tool recommends `--resolve 2250283018608626=bizmetric`. 0 unmapped in-scope rows.
- **Reconciliation (full-precision, from the data):** AWS 33,507 rows / 3562.223985747594981640; Azure 46,968 / 7556.251091334140002788; combined 80,475 / 11118.475077081734984428 (displays 11,118.48). Identical before and after; resolved plan moves 85,166 in-scope rows (billing 80,475, rollups 3,832, prices 680, 179 operational) to `bizmetric`. Native `aws_*` (966) and notification/access-request rows (5) stay `default` by design.
- **Lifecycle on the copy:** dry-run (both plans) → rollback; wrong `--confirm` refused; apply → verify PASS; second apply no-op; rollback → verify PASS; drift row made apply refuse; owner (non-superuser) mode passed and forced RLS restored.
- **Restricted-role visibility:** 600/600 — `bizmetric` sees exactly its rows/sums; `default`, other tenants and no-context see 0. The migration tool refuses the runtime login.
- **Forward stamping:** billing usage/price rows and rebuilt rollups take the tenant as explicit → session RLS tenant → single connection owner, else stay `default` with a warning. The ingestion adapter refuses `default`-owned jobs and cross-tenant jobs.
- Runbook: `docs/TENANT_DATA_MIGRATION_RUNBOOK.md`. Not to be applied to the live DB until the owner decides the workspace mapping and takes a backup.

## 4. Worker deployment readiness

`python -m cloud_recommender.workers.finops_worker`, independent of FastAPI. Typed `FINOPS_WORKER_*` config; startup DB-identity validation (exit 2 if unsafe); tenants only via `list_schedulable_tenant_ids` then per-tenant RLS; advisory-lock single-scheduler (all instances execute); lease recovery at start and release on shutdown; SIGINT/SIGTERM/SIGBREAK + stop-file graceful stop; `/healthz`+`/readyz` and health file; sanitized logs; `ACTIVE_SESSION_ONLY` preserved (zero new scheduled provider calls after presence expiry). Real provider path fails fast with 403 `SQL_APPROVAL_REQUIRED` without a signed token. Subprocess tests 4/4: privileged login refused; active tenant 4 calls / inactive 0; presence expiry → 0 calls; graceful stop exit 0; restart recovers 1 lease; two instances → exactly 1 leader, 0 double-schedule, 1.06 s failover. Guide: `docs/WORKER_DEPLOYMENT.md`. Fixed: retention purge ran without tenant context (deleted nothing under RLS) — now per tenant; old `__main__` served only `default` — now delegates to the new entrypoint.

## 5. Frontend synchronization

5 s version poll + SSE run only while signed in and visible (signed-out tab: 0 requests); per-tenant versions (tenant switch no longer hides updates); tabs share poll results via BroadcastChannel; coordinator sends `refresh_kind` (`provider_ingestion` only when `/auth/me` shows Analyst/Admin and scoped to a connection, else `persisted_data`; 403 falls back). Measured: worker→DOM p50 2.9 s / max 4.6 s; manual refresh→another tab 0.46 s; 20 polls in 95 s; two tabs 8 polls in 40 s (vs ~16). No Redis/Kafka.

## 6. Browser acceptance (57/57, run 4, 364 s)

All H.1 scenarios plus: viewer `persisted_data` 200 + version bump + no job; viewer `provider_ingestion` 403; analyst `provider_ingestion` enqueues (dbu_usage reports approval-required); the new worker subprocess; poll cadence and two-tab dedupe. Screenshots and logs in `docs/evidence/05_8h2/browser/`.

## 7. Remaining owner decisions

1. **AWS workspace `2250283018608626` tenant** before any live tenant migration (recommend `bizmetric`; both claimants resolve to the bizmetric organization — see §3).
2. **Standing approval for unattended paid SQL ingestion** — *not granted* (preserved): every provider refresh still enqueues with `sql_approved=False`; paid SQL needs the separate explicit gate each time, and `ACTIVE_SESSION_ONLY` is preserved.
3. **Apply migrations 0032 + 0033 and the reviewed tenant migration to the developer/live DB** — still not applied; needs a backup + the workspace decision.

(D4 and D5 are now **approved and implemented** — see §1; no longer pending.)

## 8. Branch-freeze readiness

Code is ready. All approved decisions D1–D6 are implemented (D4/D5 added 18 Dec), configuration is deterministically isolated across working directories (tests never read a developer `.env`), and the live-coupled AWS tests are opt-in. What remains before freeze is **operational, not code**: apply 0032/0033 + the reviewed tenant migration to the live DB (needs a backup + the workspace-tenant decision), set `ORGANIZATION_CONNECTION_TENANTS_JSON` and `SERVICE_PRINCIPAL_LOGIN_IDENTITIES_JSON`, keep paid-SQL approval explicit, and verify the production DB identity/roles from a hosted runtime. Commands: `docs/FINOPS_H2_DEPLOYMENT_COMMAND_SHEET.md`.

## Follow-ups flagged (non-blocking)

- `services/inventory/gcp_inventory.py` calls the developer `gcloud` CLI token in any environment (~7 s on `/connections`); must not fall back to CLI in production.
- API hosting: set uvicorn `--timeout-keep-alive` above the proxy idle timeout (the 5 s poll equals the default keep-alive and causes `socket hang up`).
- No worker→API SSE bridge yet (e.g. PostgreSQL LISTEN/NOTIFY); the 5 s poll delivers every worker publication meanwhile.
- `frontend/src/lib/api.ts` `RefreshTriggerPayload` should declare `refresh_kind`.
- RLS child tables of access requests have no tenant column.
- **Done 18 Dec:** the live-coupled AWS tests are now opt-in `live` (`RUN_LIVE_PROVIDER_TESTS`), matching the Databricks ones, so a default run is deterministic without live credentials. The two mixed `test_phase_u4` tests were split so their benchmark assertions still run by default; no assertions weakened.
- Exact deployment commands (backup, 0032/0033, tenant migration, rollback, runtime-role validation, worker start/health) and the two required env settings are consolidated in `docs/FINOPS_H2_DEPLOYMENT_COMMAND_SHEET.md`.
- Related finding (not changed): the sibling `test_phase_05_8c` Azure-CLI / Databricks-PAT / developer-DB tests and `test_phase_05_8c_existing_connections_preserved_in_postgres` are likewise coupled to live providers and the developer DB during a normal run; owner to decide whether to gate them `live` too.
