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

## 2. IT Prerequisites (Required Before Startup)

### 2.1 Grant Key Vault Access Policy to Backend Managed Identity
On `akv-deaccelerator-dev` (`rg-deaccelerator-dev`, Access Policy mode):
```bash
az keyvault set-policy \
  --name akv-deaccelerator-dev \
  --resource-group rg-deaccelerator-dev \
  --object-id 5601d77e-a5fb-47d6-a781-d4419cfc6d89 \
  --secret-permissions get list set delete
```

### 2.2 Store Required Secrets in Key Vault
Create the following secrets in `akv-deaccelerator-dev` (never commit or echo values):
- `finops-database-url`: `postgresql+asyncpg://unifiedcloudfinops_rw:<URL_ENCODED_PASSWORD>@pgdb-digitalasset.postgres.database.azure.com:5432/<ALLOCATED_DB_NAME>?ssl=require`
- `finops-session-secret`: Random >= 32-char high-entropy string (>= 8 unique chars, no placeholder words)
- `finops-bootstrap-admin-password`: Strong >= 12-char initial admin password
- `finops-connection-encryption-key`: Base64 32-byte AES-256-GCM key (or JSON keyset expected by `KeyVaultSecretStore`)
- `finops-groq-api-key` (optional if `GROQ_ENABLED=true`)

## 3. App Service Configuration (`wa-unified-cloud-finops`)

Configure Application Settings (using Key Vault references `@Microsoft.KeyVault(VaultName=akv-deaccelerator-dev;SecretName=...)` for secrets):

| Setting | Value |
| :--- | :--- |
| `APP_ENV` | `production` |
| `DATABASE_URL` | `@Microsoft.KeyVault(VaultName=akv-deaccelerator-dev;SecretName=finops-database-url)` |
| `SESSION_SECRET` | `@Microsoft.KeyVault(VaultName=akv-deaccelerator-dev;SecretName=finops-session-secret)` |
| `APP_BOOTSTRAP_USERNAME` | `admin` |
| `APP_BOOTSTRAP_EMAIL` | `pratik.bingewar@bizmetric.com` |
| `APP_BOOTSTRAP_PASSWORD` | `@Microsoft.KeyVault(VaultName=akv-deaccelerator-dev;SecretName=finops-bootstrap-admin-password)` |
| `CONNECTION_KEY_PROVIDER` | `keyvault` |
| `KEY_VAULT_URL` | `https://akv-deaccelerator-dev.vault.azure.net/` |
| `CONNECTION_KEY_SECRET_NAME` | `finops-connection-encryption-key` |
| `CORS_ORIGINS` | `https://<PRODUCTION_FRONTEND_HOST>` (must be `https://`, no `*` or `localhost`) |
| `SCM_DO_BUILD_DURING_DEPLOYMENT` | `true` |
| `WEBSITES_PORT` | `8000` |

Startup command:
```bash
az webapp config set \
  --resource-group rg-unified-cloudfinops-platform \
  --name wa-unified-cloud-finops \
  --startup-file "bash /home/site/wwwroot/startup.sh"
```

## 4. Backend Artifact Deployment

Artifact: `wa-unified-cloud-finops-phase1-v1.0.0.zip` (`880,062` bytes, SHA-256 `8038146eb745b91f157f07749202cc574da53d425208e80115cc2cbd79c462d0`)

```bash
az webapp deploy \
  --resource-group rg-unified-cloudfinops-platform \
  --name wa-unified-cloud-finops \
  --src-path wa-unified-cloud-finops-phase1-v1.0.0.zip \
  --type zip
```

Verify readiness after restart:
```bash
curl -fsS https://wa-unified-cloud-finops-h8dkabdpabbdasam.centralindia-01.azurewebsites.net/health/ready
```
