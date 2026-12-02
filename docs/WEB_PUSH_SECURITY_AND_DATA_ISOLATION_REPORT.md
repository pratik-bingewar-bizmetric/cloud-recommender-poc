# Web Push Security & Data Isolation Report (Phase N1)

> **Date:** 1 December 2026

---

## 1. Security Controls Implemented

- **VAPID Key Hygiene:** `WEB_PUSH_VAPID_PRIVATE_KEY` is stored exclusively on the backend as `pydantic.SecretStr` in `backend/.env` (excluded via `.gitignore`) and never exposed to frontend bundles, API responses, or logs.
- **Subscription Encryption at Rest:** Browser `p256dh` and `auth` keys are encrypted with `cryptography.fernet.Fernet` before storage in `notification_device_subscriptions.encrypted_keys`.
- **SSRF Prevention (`validate_push_endpoint`):** Requires `https://`, rejects `localhost`, loopback, private, link-local, and raw IP addresses, and restricts endpoints to the maintained push-service allowlist (`fcm.googleapis.com`, `android.googleapis.com`, `updates.push.services.mozilla.com`, `*.notify.windows.com`, `*.push.apple.com`).
- **Tenant & User Isolation:** All `/api/v1/notifications/*` endpoints derive `owner_key_for(user)` from the authenticated session (`CurrentUser`); browser-supplied user IDs are never trusted. Cross-user account switching on the same endpoint revokes the prior user's binding.
- **Lock-Screen Privacy & Open-Redirect Guard:** `sanitize_notification_text()` strips secrets before persistence/push, and `sanitize_internal_destination()` restricts click destinations to relative `/` application routes.
- **Rate Limiting:** Per-user sliding-window rate limits protect `/push/subscribe` and `/push/test`.

