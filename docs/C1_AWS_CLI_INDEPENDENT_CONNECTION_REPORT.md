# C1 — AWS CLI-Independent Connection & Persistence Architecture Report

**Date:** 2026-12-04  
**Branch:** `feature/unified-multicloud-platform`  
**Status:** **ACCEPTED (Local / Staging Verified; Production Key Vault & App Auth Gated)**

---

## 1. Summary of C1 Implementation

### 1.1 Request-Scoped AWS Authentication & CLI Independence
- **`backend/src/cloud_recommender/services/aws/connectivity_service.py`:**
  - Removed hardcoded dummy credentials (`AKIAIOSFODNN7EXAMPLE`) from `role_arn` mode and removed silent fallback to `os.environ` / developer CLI profiles.
  - `profile` mode is explicitly blocked when `APP_ENV=production` (`PROFILE_DISABLED_IN_PRODUCTION`), and requires an explicit profile name in local development.
  - `access_keys` mode constructs request-scoped `AwsCredentials` directly from supplied `access_key_id`, `secret_access_key`, and optional `session_token`, validates via STS `GetCallerIdentity`, and automatically discovers the 12-digit AWS `account_id` from the authenticated STS response.
  - `role_arn` mode requires configured backend bootstrap credentials (`AWS_BOOTSTRAP_ACCESS_KEY_ID` / `AWS_BOOTSTRAP_SECRET_ACCESS_KEY`), failing cleanly with `ROLE_BOOTSTRAP_NOT_CONFIGURED` if absent, and executes STS `AssumeRole` with `ExternalId`.

### 1.2 `SecretStore` Abstraction, Connection Lifecycle & Child Integrations
- **`backend/src/cloud_recommender/services/connections/secret_store.py`:**
  - `VaultBackedSecretStore`: uses Azure Key Vault (`CONNECTION_KEY_PROVIDER=keyvault`) in production and fails closed (`SecretUnavailableError`) if Key Vault is unconfigured. Uses protected local keyring + AES-GCM encryption in local development.
  - `SessionOnlySecretStore`: ephemeral in-memory TTL store for `persist_connection=False` connections (never written to PostgreSQL or disk).
- **`backend/src/cloud_recommender/services/connections/connection_manager.py` & `api/routes/connections.py`:**
  - Added `persist_connection` (Saved vs Session-only), STS `account_id` auto-discovery in `create_aws`, independent optional Databricks child integration (`databricks_auth_method`, `databricks_client_id`, `databricks_client_secret`, `databricks_warehouse_id`) that never invalidates a successful AWS connection on failure, plus `POST /api/v1/connections/{id}/disconnect`, `GET /api/v1/connections/aws/bootstrap-status`, and `POST /api/v1/connections/aws/test`.

### 1.3 Compact 4-Step Add Connection Wizard
- **`frontend/src/components/AwsConnectionWizard.tsx` & `frontend/src/components/ConnectCloudView.tsx`:**
  - **Step 1:** Connection Name, AWS Auth Method (`access_keys`, `role_arn`, dev-only `profile`), Default Region.
  - **Step 2:** Dedicated Read-Only IAM Credentials (`Access Key ID`, `Secret Access Key` with toggle, optional `Session Token`) OR Cross-Account IAM Role (`Role ARN`, app-generated `External ID`, backend bootstrap readiness banner). Never collects console passwords or personal MFA secrets.
  - **Step 3:** Optional `Include Databricks / Data Platform` checkbox (hidden by default; shows independent OAuth M2M fields only when enabled).
  - **Step 4:** `Save connection securely` vs `Session-only`, `Test Connection`, and `Connect and Save`.

---

## 2. Verification Results
- **Backend (`tests/test_phase_c1_aws_connection.py` + `ruff check`):** **5 passed** (`test_secret_store_production_fails_closed_without_keyvault`, `test_session_only_secret_store_isolation_and_delete`, `test_aws_profile_blocked_in_production_and_role_bootstrap_required`, `test_aws_access_keys_discovers_account_id_via_sts`, `test_aws_bootstrap_status_endpoint`).
- **Frontend:** `tsc --noEmit` + `next lint` + `25` unit test suites.
- **API & Charges:** **$0.00** paid API spend; zero AWS IAM/infrastructure/Key Vault mutations.

