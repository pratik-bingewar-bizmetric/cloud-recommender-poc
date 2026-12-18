# Phase 05.8-D — Autonomous Multicloud Authentication & Onboarding Acceptance Evidence

## 1. Repository & Migration State
- **Branch**: `feat/databricks-integration`
- **Base Commit**: `23b611e7dd40bcbd73a036c275a1fbddb6f9bb4d`
- **Alembic Head**: `2026_12_17_0029` (`cloud_connections` lifecycle columns + `cloud_connection_capabilities` + `cloud_connection_audit_events` with PostgreSQL `ENABLE/FORCE ROW LEVEL SECURITY` and `finops_app_runtime` grants)

## 2. Hardcoding Audit Summary (Workstream A)
- **Removed Runtime Hardcodings**:
  - `backend/src/cloud_recommender/services/aws/auth_service.py`: Replaced personal Windows path `C:\Users\pratik.bingewar\certificates\aws-combined-ca.pem` with `Path.home() / "certificates" / "aws-combined-ca.pem"`.
  - `backend/src/cloud_recommender/services/aws/cur_service.py`: Replaced `KNOWN_COST_BUCKET = "finops-cost-reports-435305479688"` with dynamic `f"finops-cost-reports-{creds.account_id}"`.
  - `backend/src/cloud_recommender/services/aws/sync_approval_service.py`: Removed `default="435305479688"` from `AwsSyncPreviewRequest`.
  - `backend/src/cloud_recommender/services/billing/azure_token_service.py`: Parameterized `subscription_id` in diagnostic/portal guidance; removed hardcoded `21` ARM resource count.
  - `backend/src/cloud_recommender/services/inventory/aws_inventory.py`: Removed hardcoded `"finops-dev"` profile; restricted optional `AWS_PROFILE` to `development`/`testing`.
- **Deployment Config**: Added Layer 1 deployment settings in `backend/src/cloud_recommender/core/config.py` and sanitized `.env.example`.

## 3. Autonomous Authentication & Lifecycle Implementation
- **Native Azure** (`backend/src/cloud_recommender/services/azure_live/autonomous_auth.py`):
  - Supports `service_principal` (`ClientSecretCredential`), `service_principal_certificate` (`CertificateCredential`), `managed_identity`, `workload_identity`, and dev-only `azure_cli` (blocked in `staging`/`production`, never silent fallback).
- **Native AWS** (`backend/src/cloud_recommender/services/aws/autonomous_auth.py`, `boto3 1.45.2` / `botocore 1.45.2`):
  - Supports `cross_account_role` (STS `AssumeRole` + platform-generated `ExternalId` + ARN/account validation + single-flight pre-expiry auto-renewal), `access_keys` (distinguishing renewable vs non-renewable static STS), `workload_identity`, and dev-only `aws_profile` (blocked in `staging`/`production`).
- **Vault, Lifecycle & Worker**:
  - Atomic credential rotation, disable, enable, archive, and AWS External ID endpoints in `connection_manager.py` and `api/routes/connections.py`.
  - `resolve_connection_credentials_for_worker` in `worker_daemon.py` resolves credentials strictly from tenant/connection DB context and blocks disabled connections.
- **Dynamic Onboarding UI**:
  - `frontend/src/components/CustomerOnboardingWizard.tsx` (8-step wizard for `NATIVE_AZURE`, `NATIVE_AWS`, `AZURE_DATABRICKS`, `AWS_DATABRICKS`) mounted in `ConnectCloudView.tsx`.

## 4. Verification & Financial Integrity
- **Migration `0029` & Financial Baseline**: `33,507` AWS rows (`$3,562.22`) + `46,968` Azure rows (`$7,556.25`) = `80,475` rows (`$11,118.47`) preserved intact.
- **CLI-Absent Subprocess Isolation**: Verified `AutonomousAzureAuthProvider` and `AutonomousAwsAuthProvider` initialize and run in `APP_ENV=production` with empty `PATH` and synthetic `HOME`.
- **Expired CLI Observation**: `aws login --profile finops-dev` expired overnight (`AUTHENTICATION_EXPIRED`), confirming why autonomous STS `AssumeRole` / Service Principal auth is required for unattended workers.
