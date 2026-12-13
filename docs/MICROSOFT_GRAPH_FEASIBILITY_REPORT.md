# Microsoft Graph & Entra SSO Feasibility Report (Phase D9.3)

**Date:** 2026-12-02  
**Branch:** `feature/unified-multicloud-platform`

---

## 1. Prerequisite Audit & Classification

| Prerequisite | Classification | Evidence / Notes |
| :--- | :--- | :--- |
| Network reachability to `login.microsoftonline.com` | **VERIFIED** | `https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration` returned HTTP `200` |
| Network reachability to `graph.microsoft.com` | **VERIFIED** | `https://graph.microsoft.com/v1.0/$metadata` returned HTTP `200` |
| Zscaler / TLS certificate validation | **VERIFIED** | OS truststore verification preserved (`httpx.AsyncClient` without `verify=False`) |
| Backend OAuth2 Authorization Code + PKCE (`S256`) + `state` + `nonce` | **VERIFIED** | Implemented in `microsoft_sso_service.py` & `microsoft_auth.py` with encrypted PostgreSQL token storage (`secret_vault.py`) |
| Delegated `POST https://graph.microsoft.com/v1.0/me/sendMail` (`saveToSentItems: true`) | **VERIFIED** | Implemented in `email_service.py` with mocked transport unit tests |
| Approved Microsoft Entra App Registration (`MICROSOFT_SSO_CLIENT_ID`, `MICROSOFT_SSO_TENANT_ID`, `MICROSOFT_SSO_CLIENT_SECRET`) | **CONFIGURATION_REQUIRED** | Not yet present in `backend/.env` |
| Exact Redirect URI Registration (`http://localhost:3000/api/v1/auth/microsoft/callback`) | **CONFIGURATION_REQUIRED** | Must be registered in Entra App Registration (Web/SPA platform matching confidential/PKCE config) |
| Delegated `Mail.Send` & `User.Read` consent | **ADMIN_APPROVAL_REQUIRED** | Pending Entra App Registration & tenant admin/user consent |
| Exchange Online mailbox availability & live Graph HTTP 202 send | **NOT_YET_VERIFIED** | Pending Entra App Registration + user interactive sign-in + controlled 1-email approval |
| Cloud provider owner metadata (`AWS Databricks` 9/9 creators) | **VERIFIED** | Verified in `adapters.py`; organizational approver authority mapping configurable via `workload_owner_mappings` |

---

## 2. Architecture Decision

- Audited `backend/pyproject.toml` and `frontend/package.json`: neither `msal` nor `@azure/msal-browser` is installed.
- Selected **Backend-Managed OAuth 2.0 Authorization Code Flow with PKCE (`S256`), `state`, and `nonce`**:
  - Keeps confidential client credentials and delegated OAuth2 access/refresh tokens strictly out of frontend JavaScript and browser storage.
  - Encrypts tokens at rest in PostgreSQL (`microsoft_account_connections`) using `CredentialCipher` (`secret_vault.py`, AES-256-GCM with AAD).
  - Routes `http://localhost:3000/api/v1/auth/microsoft/callback` seamlessly to FastAPI `/api/v1/auth/microsoft/callback` via `next.config.mjs` rewrites.

