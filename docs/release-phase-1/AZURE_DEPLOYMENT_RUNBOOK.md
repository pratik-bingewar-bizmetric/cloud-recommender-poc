# Azure Deployment Runbook — Backend (`wa-unified-cloud-finops`)

## 1. Authorized Azure Targets

| Resource | Value |
| :--- | :--- |
| Subscription | `Microsoft Azure India` (`9636348b-8445-4441-94d2-f6191f131721`) |
| Tenant ID | `fe82a67c-faa7-4d9a-bbfa-7d25b7047b41` |
| Resource Group | `rg-unified-cloudfinops-platform` |
| Backend Web App | `wa-unified-cloud-finops` (`PYTHON\|3.12`) |
| Backend URL | `https://wa-unified-cloud-finops-h8dkabdpabbdasam.centralindia-01.azurewebsites.net` |
| SCM Endpoint | `wa-unified-cloud-finops-h8dkabdpabbdasam.scm.centralindia-01.azurewebsites.net:443` (TLSv1.3 verified) |
| Managed Identity (`principalId`) | `5601d77e-a5fb-47d6-a781-d4419cfc6d89` |
| Key Vault | `akv-deaccelerator-dev` (`rg-deaccelerator-dev`, `https://akv-deaccelerator-dev.vault.azure.net/`) |
| PostgreSQL Server | `pgdb-digitalasset.postgres.database.azure.com:5432` (user: `unifiedcloudfinops_rw`) |

## 2. Deployment Mechanism — GitHub Actions OIDC (Zscaler Workaround)

Local workstation `az webapp deploy` is blocked by corporate Zscaler (`HTTP 403` on `POST /api/publish?type=zip`). Use the IT-authorized GitHub Actions workflow [`.github/workflows/deploy-backend-azure.yml`](../../.github/workflows/deploy-backend-azure.yml) targeting `release/phase-1-v1.0.0`.

### 2.1 GitHub Actions OIDC Setup (IT Action)
1. Create an Entra ID App Registration (e.g., `sp-github-cloudfinops-deploy`).
2. Add a **Federated Credential** for GitHub Actions:
   - **Organization / Repo:** `pratik-bingewar-bizmetric/cloud-recommender-poc`
   - **Entity Type:** `Environment` (`production`) — or `Branch` (`release/phase-1-v1.0.0`)
   - **Subject:** `repo:pratik-bingewar-bizmetric/cloud-recommender-poc:environment:production`
3. Assign **minimum Azure RBAC** on `wa-unified-cloud-finops` ONLY:
   - Role: `Website Contributor`
   - Scope: `/subscriptions/9636348b-8445-4441-94d2-f6191f131721/resourceGroups/rg-unified-cloudfinops-platform/providers/Microsoft.Web/sites/wa-unified-cloud-finops`
4. Configure GitHub Repository Variables (under `Settings -> Environments -> production` or repo variables):
   - `AZURE_CLIENT_ID`: `<App Registration Client ID>`
   - `AZURE_TENANT_ID`: `fe82a67c-faa7-4d9a-bbfa-7d25b7047b41`
   - `AZURE_SUBSCRIPTION_ID`: `9636348b-8445-4441-94d2-f6191f131721`

## 3. IT Key Vault & PostgreSQL Prerequisites

### 3.1 Minimum Key Vault Permissions for Backend Managed Identity
On `akv-deaccelerator-dev` (`rg-deaccelerator-dev`, Access Policy mode), grant **minimum read-only secret permissions** (`get`, `list`) to Managed Identity `5601d77e-a5fb-47d6-a781-d4419cfc6d89`:
```bash
az keyvault set-policy \
  --name akv-deaccelerator-dev \
  --resource-group rg-deaccelerator-dev \
  --object-id 5601d77e-a5fb-47d6-a781-d4419cfc6d89 \
  --secret-permissions get list
```

### 3.2 Store Required Secrets in Key Vault
Create the following secrets in `akv-deaccelerator-dev` (never commit or echo values):
- `finops-database-url`: `postgresql+asyncpg://unifiedcloudfinops_rw:<URL_ENCODED_PASSWORD>@pgdb-digitalasset.postgres.database.azure.com:5432/<ALLOCATED_DB_NAME>?ssl=require`
- `finops-session-secret`: Random >= 32-char high-entropy string (>= 8 unique chars)
- `finops-secret-key`: Random >= 32-char high-entropy string (>= 8 unique chars, for `SECRET_KEY`)
- `finops-signing-secret`: Random >= 32-char high-entropy string (>= 8 unique chars, for `FINOPS_SIGNING_SECRET`)
- `finops-bootstrap-admin-password`: Strong >= 12-char initial admin password
- `finops-connection-encryption-key`: Base64 32-byte AES-256-GCM key (or JSON keyset expected by `KeyVaultSecretStore`)
- `finops-groq-api-key` (optional if `GROQ_ENABLED=true`)

## 4. App Service Configuration (`wa-unified-cloud-finops`)

Verified against `backend/src/cloud_recommender/core/config.py` (`Settings.validate_for_serving`):

| Setting | Status | Value |
| :--- | :--- | :--- |
| `APP_ENV` | **Applied** | `production` |
| `APP_AUTH_ENABLED` | **Applied** | `true` |
| `DEBUG` | **Applied** | `false` |
| `CONNECTION_STORE` | **Applied** | `database` |
| `ALLOW_CLI_CONNECTIONS` | **Applied** | `false` |
| `SCM_DO_BUILD_DURING_DEPLOYMENT` | **Applied** | `true` |
| `ENABLE_ORYX_BUILD` | **Applied** | `true` |
| `WEBSITES_PORT` | **Applied** | `8000` |
| `APP_BOOTSTRAP_USERNAME` | **Applied** | `admin` |
| `APP_BOOTSTRAP_EMAIL` | **Applied** | `pratik.bingewar@bizmetric.com` |
| `CONNECTION_KEY_PROVIDER` | **Applied** | `keyvault` |
| `KEY_VAULT_URL` | **Applied** | `https://akv-deaccelerator-dev.vault.azure.net/` |
| `CONNECTION_KEY_SECRET_NAME` | **Applied** | `finops-connection-encryption-key` |
| `DATABASE_URL` | **Pending IT** | `@Microsoft.KeyVault(VaultName=akv-deaccelerator-dev;SecretName=finops-database-url)` |
| `SESSION_SECRET` | **Pending IT** | `@Microsoft.KeyVault(VaultName=akv-deaccelerator-dev;SecretName=finops-session-secret)` |
| `SECRET_KEY` | **Pending IT** | `@Microsoft.KeyVault(VaultName=akv-deaccelerator-dev;SecretName=finops-secret-key)` |
| `FINOPS_SIGNING_SECRET` | **Pending IT** | `@Microsoft.KeyVault(VaultName=akv-deaccelerator-dev;SecretName=finops-signing-secret)` |
| `APP_BOOTSTRAP_PASSWORD` | **Pending IT** | `@Microsoft.KeyVault(VaultName=akv-deaccelerator-dev;SecretName=finops-bootstrap-admin-password)` |
| `CORS_ORIGINS` | **Pending IT** | `https://<PRODUCTION_FRONTEND_HOST>` (`https://` only, no `*` or `localhost`) |

Startup command (already configured): `bash /home/site/wwwroot/startup.sh`

## 5. Execute Deployment & Post-Deployment Acceptance

1. Complete Section 2 & 3 prerequisites and [DATABASE_MIGRATION_REPORT.md](./DATABASE_MIGRATION_REPORT.md).
2. In GitHub Actions, run **Deploy Backend to Azure App Service** on branch `release/phase-1-v1.0.0` with `confirm_prerequisites=DEPLOY`.
3. Verify `GET /health` and `GET /health/ready` return `200 OK`.
4. Verify login (`admin`), saved connections (`4` sanitized connections), AWS/Azure historical totals, and only then create tag `v1.0.0`.
