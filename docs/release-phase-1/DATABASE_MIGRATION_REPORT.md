# Database Migration Report — Phase 1

**Source Database:** Local PostgreSQL `cloud_recommender` (`localhost:5432`, PostgreSQL 16.15)  
**Alembic Head:** `2026_12_09_0023`  
**Target Production Server:** `pgdb-digitalasset.postgres.database.azure.com:5432` (user `unifiedcloudfinops_rw`)

## 1. Artifacts Generated

1. **Full Local Backup (`finops_local_backup_20261213.dump`):**
   - Format: PostgreSQL custom archive (`pg_dump -Fc`)
   - Size: `303,909` bytes
   - SHA-256: `9d4df8f32e3db592bdb633a0d6bc4972dc96914e95ca65da1092d56ae502531a`
2. **Sanitized Production Migration SQL (`finops_prod_sanitized_20261213.sql`):**
   - Size: `939,330` bytes
   - SHA-256: `2fed1977476f6dde3506ef7d26ec69788dc4748af5f3f4edba8aff95f0906942`
   - **Sanitization Applied:**
     - Excluded `alembic_version` (managed by `alembic upgrade head`).
     - Excluded `app_users` (prevents migrating local development password hashes; production admin is bootstrapped via `APP_BOOTSTRAP_*`).
     - Excluded `app_user_sessions` (local browser sessions are not carried to production).
     - Cleared `cloud_connections.secret_ciphertext` and `cloud_connections.secret_kid` (`NULL`) and set `status = 'auth_failed'` so users re-enter cloud credentials under production Azure Key Vault encryption.
     - Prepended `CREATE TABLE` DDL for the 6 runtime-created tables not yet covered by Alembic migrations (`app_user_sessions`, `app_users`, `azure_billing_snapshots`, `azure_billing_sync_states`, `azure_provider_billing_services`, `azure_token_telemetry`).

## 2. Rehearsal Verification (`finops_rehearsal_r1`)

Executed `alembic upgrade head` (`rc=0`) followed by `psql -v ON_ERROR_STOP=1 -f finops_prod_sanitized_20261213.sql` (`rc=0`) against a fresh temporary PostgreSQL database, then dropped the temporary database.

| Dataset / Check | Local Source | Rehearsal After Restore |
| :--- | :--- | :--- |
| `aws_ai_billing_snapshots` (MONTHLY) | `$67.956745` / `55,619,819` tokens / `26` rows | `$67.956745` / `55,619,819` tokens / `26` rows |
| `azure_billing_snapshots` (actual) | `$6,771.632012` / `12` rows | `$6,771.632012` / `12` rows |
| `azure_provider_billing_services` | `$10,027.855367` / `231` rows | `$10,027.855367` / `231` rows |
| `azure_token_telemetry` | `$20.799184` / `25` rows | `$20.799184` / `25` rows |
| `databricks_job_runs` | `52` rows | `52` rows |
| `cloud_connections` | `4` rows (`3` AWS, `1` Azure) | `4` rows (`0` ciphertexts retained) |
| `app_users` / `app_user_sessions` | `1` / `47` | `0` / `0` (sanitized) |

## 3. Production Execution Commands (Once IT Provides DB Name & Password)

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://unifiedcloudfinops_rw:<PASSWORD>@pgdb-digitalasset.postgres.database.azure.com:5432/<DB_NAME>?ssl=require"
Push-Location backend
..\backend\.venv\Scripts\alembic.exe upgrade head
Pop-Location
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" "host=pgdb-digitalasset.postgres.database.azure.com port=5432 dbname=<DB_NAME> user=unifiedcloudfinops_rw sslmode=require" -v ON_ERROR_STOP=1 -f finops_prod_sanitized_20261213.sql
```
