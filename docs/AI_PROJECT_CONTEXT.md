# AI Project Context — Cloud Recommender & Multicloud FinOps Platform

## Git & Repository State
- **Branch**: `feat/react-vite-migration`
- **Base Commit (05.9 freeze / `v05.9-freeze-rc1`)**: `0edc381cc112898ebde5b67eb645117e4ce47e58`
- **Current Phase**: `06.3` React/Vite view migration + `06.4-C/D` demo connectivity & refresh hotfixes (21 Dec 2026). All 12 placeholder routes in `frontend-vite/` replaced with real page wrappers mounting migrated business components (`DashboardView`, `ArchitectPage`, `SectionCloudScopeInventory`, `SectionCentralizedMonitoring`, `SectionMultiCloudCompare`, `ConfigurationView`, `DatabricksWorkspaceDetailView`, `FinOpsCommandCenterView`, `ConnectCloudView`, `AwsResourceDiscoveryView`, `AccessRequestCenterView`, `SettingsView`). Phase 06.4-C resolved Next.js demo blockers & backend Databricks auth: same-origin `/api/v1` proxy & SSE (`{ withCredentials: true }`), auth-gated heartbeat & fallback-only 5s polling, in-flight GET deduplication + timeouts, 401/403/404 retry circuit breakers, direct REST PAT validation (`GET /api/2.0/preview/scim/v2/Me`) bypassing 300s SDK metadata discovery, and `_databricks_record` lookup before deployment fallback in `authorization.py` (restoring visibility and live `success=true` PAT auth for AWS `2250283018608626` and Azure `642006393507276`). Next: Phase 06.4 test migration; Next.js not removed.
- **Prior Phase**: `06.1` React+Vite foundation complete (18 Dec 2026). `frontend-vite/` scaffolded parallel to the frozen `frontend/`: Vite 7.3.8, React 18.3.1, TypeScript 5.6 strict, react-router-dom 7, Tailwind 3.4, Vitest 3 + RTL + jsdom, Playwright 1.66. Typecheck/lint/4 unit tests/production build/convention+secret checks green; same-origin `/api` proxy verified (health 200, no-cookie 401). See `docs/REACT_PHASE_06_1_ACCEPTANCE.md`. **Permanent frontend conventions:** no CSS at-import (local `@font-face` + Tailwind directives) and no internal path aliases (`@/`,`~/`) — relative imports only, no alias config; enforced by ESLint + `frontend-vite/scripts/conventions-core.mjs` + a Vitest test. Next: owner sign-off → Phase 06.2 module migration; Next.js not removed. 05.9 freeze shipped — commit `0edc381` on `feat/databricks-integration` (pushed), tag `v05.9-freeze-rc1`, branch `feat/react-vite-migration` (checked out). Migrations 0032/0033 and the default→bizmetric tenant migration were applied to the developer DB and verified (AWS 33,507 / Azure 46,968 / combined 80,475 / USD 11,118.48; residual default 0). Audit docs: `docs/REACT_MIGRATION_AUDIT.md`, `REACT_TARGET_ARCHITECTURE.md`, `REACT_FEATURE_PARITY_MATRIX.md`, `REACT_MIGRATION_TRACKER.md`. Next: owner sign-off → Phase 06.1 scaffold `frontend-vite/`. For production rollout the operational steps in `docs/FINOPS_H2_DEPLOYMENT_COMMAND_SHEET.md` still apply (set org/SP JSON settings, keep paid-SQL approval explicit, verify prod DB roles from a hosted runtime).
- **Alembic Head**: `2026_12_17_0033` (0029 capability/lifecycle; 0030 refresh settings/history; 0031 presence; 0032 RLS on 33 tenant tables + scheduler tenant directory; 0033 RLS on the last 6 tables via SECURITY DEFINER helpers + definer-owner fix). Developer DB is now at `2026_12_17_0033` (0032/0033 applied 18 Dec; default→bizmetric tenant migration applied + verified). A fresh pre-migration backup exists outside Git.
- **AI Routing**: `SharedGroqClient` (`groq_shared.py`) serves both `complete()` and `complete_structured()` using `GROQ_MODEL=openai/gpt-oss-120b` + `GROQ_FALLBACK_MODEL=openai/gpt-oss-20b` when `GROQ_ENABLED=true`.
- **AWS Bootstrap**: `aws_default_region=eu-north-1`, `aws_platform_principal_arn`, `aws_bootstrap_access_key_id`/`aws_bootstrap_secret_access_key` (local dev) or ECS/EKS/EC2 workload identity (prod), and single authoritative HMAC/persisted External ID (`connections.py`).

## Architecture Summary
- **Backend**: FastAPI + SQLAlchemy 2.0 (asyncpg) + PostgreSQL + Alembic + LangGraph + `boto3`/`botocore` + `azure-identity` + `databricks-sdk`.
- **Frontend**: Next.js 14 (App Router), React 18, TypeScript (`strict`), Tailwind CSS (Bizmetric design system).
- **Worker/Queue**: PostgreSQL-backed `IngestionQueueService` + `FinopsWorkerDaemon` with leases, generation fencing, and per-tenant concurrency limits.
- **Security**: AES-256-GCM `CredentialCipher` with tenant-bound + connection-bound AAD; fail-closed forced RLS on all tenant tables (0032 + 0033); application login separate from cloud-connector auth (`core/machine_identity.py`); centralized connection authorization (`services/connections/authorization.py`) with `MANAGE` lifecycle gating (D5: owner-or-admin for personal connections, admin-only for shared, scoped so admin never widens data reads); owner-scoped per-user notification management (D4); NOLOGIN `finops_app_runtime` assumed by dedicated restricted API/worker logins, enforced by default in staging/production with startup identity validation (`docs/FINOPS_RUNTIME_DB_SECURITY.md`); deny-by-default route classification; deterministic test config isolation (`core/config.resolve_env_files` loads absolute `.env` paths, nothing under `APP_ENV=testing`); zero-execution / read-only cloud guardrails.

## Authentication Architecture (4 Independent Categories)
1. `NATIVE_AZURE`: `ClientSecretCredential`, `CertificateCredential`, `ManagedIdentityCredential`, `WorkloadIdentityCredential` (`azure_cli` strictly dev-only, never silent fallback).
2. `NATIVE_AWS`: `boto3` STS `AssumeRole` (`cross_account_role` + platform-generated `ExternalId` + pre-expiry auto-renewal), `access_keys`, `workload_identity` (`aws_profile` strictly dev-only).
3. `AZURE_DATABRICKS`: Encrypted workspace PAT / OAuth M2M (independent from native Azure).
4. `AWS_DATABRICKS`: Encrypted workspace PAT / OAuth M2M (independent from native AWS).

## Important File Locations
- Config & Env: `backend/src/cloud_recommender/core/config.py`, `.env.example`
- DB & Models: `backend/src/cloud_recommender/db/models.py`, `backend/src/cloud_recommender/db/session.py`, `backend/src/cloud_recommender/db/repositories/connection_repo.py`
- Auth & Vault: `backend/src/cloud_recommender/core/secret_vault.py`, `backend/src/cloud_recommender/services/azure_live/autonomous_auth.py`, `backend/src/cloud_recommender/services/aws/autonomous_auth.py`, `backend/src/cloud_recommender/services/connections/connection_manager.py`
- FinOps & Worker: `backend/src/cloud_recommender/api/routes/finops.py`, `backend/src/cloud_recommender/services/databricks/sql_rollup_service.py`, `backend/src/cloud_recommender/services/databricks/worker_daemon.py`
- Frontend Onboarding & FinOps: `frontend/src/components/ConnectCloudView.tsx`, `frontend/src/components/CustomerOnboardingWizard.tsx`, `frontend/src/components/finops/*`

## Persisted Baseline & Test Status
- Persisted billing baseline: `80,475` rows (`33,507` AWS Databricks `$3,562.22` + `46,968` Azure Databricks `$7,556.25` = `$11,118.47`).
- Phase 05.8-B load test P95 @ 100 concurrency: `0.790s` (`period=all`), `0.711s` (`period=month`).
- Phase 05.8-G / G.1 (Migrations `2026_12_17_0030`–`0031`): `customer_refresh_settings`, `finops_refresh_history`, and `customer_active_sessions` with RLS; default `ACTIVE_SESSION_ONLY` mode with 30s presence heartbeats, 90s timeout/hidden grace, immediate login catch-up, `/api/v1/refresh/*` + SSE, `FinopsWorkerDaemon` presence-gated scheduling & pre-execution recheck, `RefreshCoordinatorProvider` + `useRefreshManager`, and universal `RefreshButton` coverage across all data-bearing pages and tabs.
- Frontend: `test` (28 suites), `lint`, `typecheck`, `build` green.

## Non-Negotiable Constraints
- Read-only cloud roles (`Reader`, `Cost Management Reader`, `Monitoring Reader`); zero automated infrastructure mutations.
- Deterministic pricing only; never mark missing telemetry/prices as `0`.
- Do not start paid SQL warehouses without explicit approval.
- Do not begin Phase 05.9 branch freeze or Phase 06 React+Vite migration prematurely.
