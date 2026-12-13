# Microsoft Entra Configuration Guide (Phase D9.3)

**Date:** 2026-12-02  
**Target Environment:** Local Development (`http://localhost:3000`) & Production

---

## 1. Required IT / Entra App Registration Settings

1. **Application Type:** Single-tenant organizational Entra ID App Registration (recommended) in your approved Microsoft Entra tenant.
2. **Redirect URI (Web platform):**
   - Local development: `http://localhost:3000/api/v1/auth/microsoft/callback`
   - Production: `https://<your-finops-domain>/api/v1/auth/microsoft/callback`
3. **API Permissions (Delegated ONLY — Least Privilege):**
   - `openid`
   - `profile`
   - `email`
   - `offline_access`
   - `User.Read` (Microsoft Graph — Delegated)
   - `Mail.Send` (Microsoft Graph — Delegated)
   - **DO NOT GRANT:** `Mail.Read`, `Mail.ReadWrite`, `Directory.Read.All`, or Application `Mail.Send`.
4. **Client Secret (Confidential Web Client):**
   - Generate a client secret in Entra ID → Certificates & secrets and store it securely in `backend/.env` (never in source control).

---

## 2. Backend Environment Variables (`backend/.env`)

```env
MICROSOFT_SSO_ENABLED=true
MICROSOFT_SSO_TENANT_ID=<your-entra-tenant-guid>
MICROSOFT_SSO_CLIENT_ID=<your-entra-app-client-id>
MICROSOFT_SSO_CLIENT_SECRET=<your-entra-app-client-secret>
MICROSOFT_SSO_REDIRECT_URI=http://localhost:3000/api/v1/auth/microsoft/callback
MICROSOFT_SSO_APP_RETURN_URL=http://localhost:3000/?view=settings&section=microsoft-account
EMAIL_PROVIDER=graph
```

> Keep `EMAIL_PROVIDER=mock` in CI and automated test environments.

