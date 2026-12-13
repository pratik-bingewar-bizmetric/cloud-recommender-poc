# Enterprise Email Configuration Requirements (Phase D9.2)

**Date:** 2026-12-02  
**Branch:** `feature/unified-multicloud-platform`  
**Current Mode:** `EMAIL_PROVIDER=mock` (`MOCK_SIMULATED`)

---

## 1. Overview

The Phase D9 Enterprise Access Request workflow supports owner notifications, approval tracking, and audit logging. In local/POC environments, email delivery runs safely in mock mode (`EMAIL_PROVIDER=mock`) so no external emails are transmitted without explicit enterprise SMTP/API configuration.

---

## 2. Mock vs. Production Delivery Distinction

To ensure operators never mistake a simulated local notification for a delivered enterprise email:

- **`EmailDeliveryStatus.MOCK_SIMULATED`** (`backend/src/cloud_recommender/schemas/access_requests.py`, `backend/src/cloud_recommender/services/access_requests/email_service.py`): Used whenever `EMAIL_PROVIDER=mock` records an entry in the mock email outbox.
- **UI Badge (`frontend/src/components/access/AccessRequestCenterView.tsx`):** Displays `"Simulated (Mock)"` for `MOCK_SIMULATED` records, clearly distinguishing local simulation from real external SMTP/provider delivery.

---

## 3. Enterprise Readiness Checklist (Before Enabling Live Email)

1. Configure an approved enterprise SMTP relay or transactional email provider (e.g., Microsoft 365 / Exchange Online SMTP Relay, Amazon SES, or SendGrid) via environment variables outside source control.
2. Verify SPF, DKIM, and DMARC alignment for the sender domain.
3. Validate recipient allowlists or domain restrictions in staging before enabling `EMAIL_PROVIDER` for production tenants.
4. Confirm audit log retention for sent notification payloads, timestamps, and delivery status transitions.
5. Keep `EMAIL_PROVIDER=mock` for all automated CI, offline, and local development runs (mandatory offline/mock capability per `AGENTS.md`).
6. For per-user delegated Microsoft Graph sending (`POST https://graph.microsoft.com/v1.0/me/sendMail`), register the organizational Entra App (`MICROSOFT_SSO_TENANT_ID`, `MICROSOFT_SSO_CLIENT_ID`, `MICROSOFT_SSO_CLIENT_SECRET`, `MICROSOFT_SSO_REDIRECT_URI=http://localhost:3000/api/v1/auth/microsoft/callback`) with delegated `User.Read`, `Mail.Send`, `openid`, `profile`, `email`, and `offline_access` permissions (see [MICROSOFT_ENTRA_CONFIGURATION_GUIDE.md](MICROSOFT_ENTRA_CONFIGURATION_GUIDE.md)).

