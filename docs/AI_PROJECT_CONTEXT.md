# AI Project Context — Cloud Recommender & Multicloud FinOps Platform

## Git & Repository State
- **Branch**: `feat/databricks-integration`
- **Base Commit (05.8-C)**: `23b611e7dd40bcbd73a036c275a1fbddb6f9bb4d`
- **Current Phase**: `05.8-H.2` closed 18 Dec 2026 (see `docs/FINOPS_PHASE_05_8H2_ACCEPTANCE.md`); decisions D1–D6 all approved and implemented; freeze pending operational steps only — apply 0032/0033 + the reviewed tenant migration to the live DB (needs backup + the AWS workspace-tenant decision), set the two org/SP JSON settings, keep paid-SQL approval explicit, verify prod DB roles from a hosted runtime. Deployment commands: `docs/FINOPS_H2_DEPLOYMENT_COMMAND_SHEET.md`.
- **Alembic Head**: `2026_12_17_0033` (0029 capability/lifecycle; 0030 refresh settings/history; 0031 presence; 0032 RLS on 33 tenant tables + scheduler tenant directory; 0033 RLS on the last 6 tables via SECURITY DEFINER helpers + definer-owner fix). Developer DB still at `0031`; 0032/0033 not yet applied there.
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
