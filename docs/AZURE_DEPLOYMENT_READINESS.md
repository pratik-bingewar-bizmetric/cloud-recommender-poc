# Bizmetric FinOps — Azure Deployment Readiness (D1–D3)

**Date:** 2026-12-09  
**Branch:** `feature/unified-multicloud-platform`  
**Alembic Head:** `2026_12_05_0022 (head)`  
**Readiness Decision for D4–D6:** **CONDITIONAL GO** (Code & builds verified; gated on Azure PostgreSQL Flexible Server provisioning, Key Vault secret population, and Managed Identity RBAC).

---

## 1. Existing Reusable Azure Resources (`9636348b-8445-4441-94d2-f6191f131721`)
| Resource | Resource Group | Region | Status / Reuse |
| :--- | :--- | :--- | :--- |
| **`FinopsBackendApp`** (`app,linux`, `PYTHON\|3.12`) | `bizmetric-central-platform-genai` | `centralindia` | **Reuse** (`httpsOnly: true`, host `finopsbackendapp-f3a0dya4cpederg0.centralindia-01.azurewebsites.net`, startup: `python -m uvicorn cloud_recommender.main:app --app-dir src --host 0.0.0.0 --port 8000`) |
| **`akv-deaccelerator-dev`** (Azure Key Vault) | `rg-deaccelerator-dev` | `centralindia` | **Reuse or provision dedicated FinOps Key Vault** (note: private-link configured; verify network/firewall access from App Service) |

---

## 2. Exact Required Azure Resources & Missing Permissions
1. **Frontend Azure App Service (`app,linux`, `NODE|20-lts`):** e.g., `FinopsFrontendApp` in `bizmetric-central-platform-genai` (`centralindia`), `HTTPS Only = true`.
2. **Azure Database for PostgreSQL Flexible Server:** e.g., `finops-pg-centralindia` (`PostgreSQL 16`, TLS `require`, restricted firewall / VNet integration).
3. **Managed Identity & RBAC (Missing on `FinopsBackendApp` — `identity: null`):**
   - Enable System-Assigned Managed Identity on `FinopsBackendApp`.
   - Assign **`Key Vault Secrets User`** on the target Key Vault for `FinopsBackendApp`'s Managed Identity.
   - Store `CONNECTION_KEY_SECRET_NAME` (32-byte base64 key) and `APP_BOOTSTRAP_PASSWORD` / `SESSION_SECRET` / `GROQ_API_KEY` in Key Vault.

---

## 3. Production Environment Variable Checklist

### Backend (`FinopsBackendApp`)
- `APP_ENV=production`
- `DEBUG=false`
- `APP_AUTH_ENABLED=true`
- `APP_BOOTSTRAP_USERNAME=admin`
- `APP_BOOTSTRAP_EMAIL=admin@bizmetric.com`
- `APP_BOOTSTRAP_PASSWORD=<strong-12+-char-password-from-keyvault>`
- `SESSION_SECRET=<32+-char-random-secret>`
- `SECRET_KEY=<32+-char-random-secret>`
- `FINOPS_SIGNING_SECRET=<32+-char-random-secret>`
- `DATABASE_URL=postgresql+asyncpg://<user>:<pass>@<server>.postgres.database.azure.com:5432/<db>?ssl=require`
- `CONNECTION_STORE=database`
- `CONNECTION_KEY_PROVIDER=keyvault`
- `KEY_VAULT_URL=https://<your-vault>.vault.azure.net/`
- `CONNECTION_KEY_SECRET_NAME=finops-connection-encryption-key`
- `CORS_ORIGINS=["https://<frontend-app>.azurewebsites.net"]`
- `ALLOW_CLI_CONNECTIONS=false`
- `ALLOW_DEMO_FIXTURES=false`
- `DEV_AUTH_ENABLED=false`
- `GROQ_ENABLED=true`
- `GROQ_API_KEY=<from-keyvault>`

### Frontend (`FinopsFrontendApp`)
- `NODE_ENV=production`
- `INTERNAL_BACKEND_URL=https://finopsbackendapp-f3a0dya4cpederg0.centralindia-01.azurewebsites.net`
- `NEXT_PUBLIC_API_BASE_URL=` *(empty — browser uses same-origin `/api/v1/*` Next.js rewrite proxy)*

---

## 4. Database Backup & Restore Commands (No Plaintext Secrets)
> **Security Rule:** Exclude `cloud_connections.secret_ciphertext` / `secret_kid` (or clear `secret_ciphertext = NULL` after restore) and re-enter cloud credentials via **Renew Credentials** backed by Azure Key Vault.

```bash
# 1. Backup historical financial, user, and connection metadata from local PostgreSQL
pg_dump "$LOCAL_DATABASE_URL" --format=custom --no-owner --no-acl \
  --file=finops_backup_20261209.dump

# 2. Restore schema and historical records into Azure PostgreSQL Flexible Server
pg_restore --dbname="$AZURE_POSTGRES_URL" --no-owner --no-acl --clean --if-exists \
  finops_backup_20261209.dump

# 3. Clear local-key ciphertext so credentials are re-bound cleanly under Azure Key Vault
psql "$AZURE_POSTGRES_URL" -c "UPDATE cloud_connections SET secret_ciphertext = NULL, secret_kid = NULL, status = 'ready_to_connect';"
```

---

## 5. Deployment, Startup & Rollback Commands

### Backend (`FinopsBackendApp`)
```bash
# Deploy backend package (zip deploy) and set startup command
az webapp config set -g bizmetric-central-platform-genai -n FinopsBackendApp \
  --startup-file "python -m uvicorn cloud_recommender.main:app --app-dir src --host 0.0.0.0 --port 8000"
az webapp deploy -g bizmetric-central-platform-genai -n FinopsBackendApp --src-path backend.zip --type zip
```

### Frontend (`FinopsFrontendApp` — Next.js `output: "standalone"`)
```bash
npm --prefix frontend ci
npm --prefix frontend run build
# Package .next/standalone + .next/static + public into frontend.zip
az webapp config set -g bizmetric-central-platform-genai -n FinopsFrontendApp \
  --startup-file "node server.js"
az webapp deploy -g bizmetric-central-platform-genai -n FinopsFrontendApp --src-path frontend.zip --type zip
```

### Rollback Procedure
1. Swap/redeploy previous App Service deployment slot or zip artifact (`az webapp deployment slot swap`).
2. Restore pre-migration PostgreSQL snapshot (`pg_restore` from `finops_backup_20261209.dump` or Azure PostgreSQL PITR).
3. Verify `GET /api/v1/health` (`200 OK`) and `GET /api/v1/health/ready` (`200 OK`).

---

## 6. D1–D3 Verification Results
- **Backend (`ruff check` + `pytest tests/test_phase_d1_d3_deployment_readiness.py -v`):** **3/3 passed** (`8.87s`) — Argon2id hashing, D3 production fail-closed validation, `POST /login` / `GET /me` / `POST /logout` + CSRF, D2 in-place credential renewal (`409 SCOPE_MISMATCH` + same UUID preserved), and `migrate_demo_ownership`.
- **Frontend (`tsc --noEmit` + `next lint` + `next build` with `output: "standalone"`):** **0 errors**, exit code `0`.
- **Chrome `1440x900` E2E:** Verified `LoginPage` render, invalid login rejection, valid Argon2id login -> `ConnectCloudView`, and `Sign Out` -> `LoginPage` with **0 HTTP 5xx**.

---

## 7. P0.2 Readiness & Verification Updates
- **Alembic Head Updated:** `2026_12_09_0023` (`add_cloud_connection_credential_expires_at`) adds `credential_expires_at` (`TIMESTAMPTZ`) to `cloud_connections`. Run `alembic upgrade head` against Azure PostgreSQL during deployment.
- **AWS Credential Recovery & Historical Fallback:**
  - `POST /api/v1/connections/{id}/renew` and `PATCH /api/v1/connections/{id}` allow replacing unreadable/expired credentials in-place without decrypting the previous ciphertext, preserving connection UUID (`061000b0-3641-4fb7-a3e7-5b26cb9fcdae`), AWS account ID (`435305479688`), ownership, and historical billing/AI records.
  - `GET /api/v1/aws/ai/token-economics` (`refresh=false`) and `Select Account` fallback open persisted historical data even when live credentials require update, without displaying stale `sts: connected` badges.
- **Security Hygiene for Azure Deployment:**
  - Never transfer local weak passwords, `.local-secrets/connection.key`, temporary AWS credentials, or `app_user_sessions` to Azure.
  - Production continues to enforce `CONNECTION_KEY_PROVIDER=keyvault` and strong `APP_BOOTSTRAP_PASSWORD` validation in `Settings.validate_for_serving()`.
- **UI & 6-Viewport Responsive Acceptance:**
  - Full-screen edge-to-edge `LoginPage`, simplified 3-action `ConnectCloudView` cards (`Edit Details`, `Remove`, `Select Account`), and consolidated `Edit Details` modal verified with `0px` horizontal overflow across `360x800`, `390x844`, `768x1024`, `1024x768`, `1440x900`, and `1920x1080`.
  - Targeted backend suite: `7 passed`; Frontend `typecheck`, `next lint`, and `next build` exited with code `0`.

---

## 8. P0.4 Connection Authentication Fix
- **AWS Wizard Root Causes Fixed:**
  - `AwsConnectionWizard.tsx` `API_BASE` defaulted to `http://127.0.0.1:8000` (dropping `localhost` session cookies -> `401 AUTHENTICATION_REQUIRED`), omitted `X-CSRF-Token`, did not `.trim()` `secretAccessKey`, and ignored `data.error.message` (displaying generic `"AWS connection test failed."`).
  - `POST /api/v1/connections/aws/test` and `create_aws()` now run `include_discovery=False` (STS `GetCallerIdentity` only, zero Cost Explorer/CloudWatch calls).
- **Standardized Error Contracts:**
  - AWS errors mapped to `AWS_SESSION_EXPIRED`, `AWS_SESSION_TOKEN_MISSING`, `AWS_INVALID_CREDENTIALS`, `AWS_SIGNATURE_INVALID`, `AWS_ACCESS_DENIED`, `AWS_ACCOUNT_MISMATCH`, `AWS_CREDENTIAL_UNREADABLE`, `AWS_TLS_ERROR`, `AWS_NETWORK_TIMEOUT`.
  - Azure errors mapped to `AZURE_INVALID_TENANT`, `AZURE_INVALID_CLIENT`, `AZURE_INVALID_CLIENT_SECRET`, `AZURE_CLIENT_SECRET_EXPIRED`, `AZURE_SUBSCRIPTION_ACCESS_DENIED`, `AZURE_SUBSCRIPTION_MISMATCH`, `AZURE_TLS_ERROR`, `AZURE_NETWORK_TIMEOUT`.
  - `GET /api/v1/connections` fails loudly (`503 DATABASE_UNAVAILABLE`) on DB errors rather than returning an empty list.
- **Verification:** `test_p04_aws_azure_connection_auth.py` + `test_phase_d1_d3_deployment_readiness.py` (`6 passed in 6.57s`), `next build` (`exit 0`), and live Chrome `1440x900` + `390x844` verified. Live AWS STS & Azure SP credential entry through the UI remains ready for user-supplied credentials.
