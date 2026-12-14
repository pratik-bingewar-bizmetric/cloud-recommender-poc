# Rollback Runbook — Phase 1 (`wa-unified-cloud-finops`)

## 1. Application Code Rollback

1. **Re-deploy previous known-good ZIP or stop Web App:**
   - Note: `wa-unified-cloud-finops` is a fresh deployment target (do **not** touch `FinopsBackendApp`).
   - To immediately halt traffic on failure:
     ```bash
     az webapp stop --resource-group rg-unified-cloudfinops-platform --name wa-unified-cloud-finops
     ```
   - To roll back to a prior commit:
     ```bash
     git checkout <previous-verified-sha>
     # Rebuild ZIP and run az webapp deploy
     ```

## 2. Database Rollback

1. **Before any schema migration in production**, take a pre-change backup with `pg_dump -Fc`.
2. **Alembic downgrade (if schema-only rollback is required):**
   ```bash
   cd backend
   DATABASE_URL="<PROD_URL>" alembic downgrade <target_revision>
   ```
3. **Full data restore from pre-cutover dump:**
   ```bash
   pg_restore --clean --if-exists -h pgdb-digitalasset.postgres.database.azure.com -U unifiedcloudfinops_rw -d <DB_NAME> <BACKUP_FILE>.dump
   ```

## 3. Credential / Key Vault Rollback

- Local secret ciphertexts are intentionally nulled in `finops_prod_sanitized_20261213.sql`.
- Rotating `CONNECTION_KEY_SECRET_NAME` in `akv-deaccelerator-dev` invalidates stored connection secrets; restore the prior Key Vault secret version from Key Vault soft-delete/version history if an accidental rotation occurs.
