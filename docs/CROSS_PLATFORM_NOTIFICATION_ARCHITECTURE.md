# Cross-Platform Notification Architecture (Phase N1)

> **Date:** 1 December 2026  
> **Standards:** W3C Push API, Notifications API, Service Workers, VAPID (RFC 8292), Web Push Encryption (RFC 8291 via `pywebpush`)

---

## 1. End-to-End Architecture

```mermaid
flowchart LR
    UI["FinOps PWA (Next.js + sw-notifications.js)"] -->|"HTTPS /api/v1/notifications/push/subscribe"| API["FastAPI Notifications Router"]
    API -->|"Fernet-encrypted keys"| PG[("PostgreSQL Outbox & Subscriptions")]
    Worker["NotificationDeliveryWorker (lifespan)"] -->|"Polls due events"| PG
    Worker -->|"pywebpush + VAPID + TLS"| PushSvc["Browser Push Service (FCM / WNS / Apple / Mozilla)"]
    PushSvc -->|"Background push event"| UI
```

---

## 2. Key Components

- **PWA Manifest & Icons:** `frontend/public/manifest.webmanifest` (`FinOps Platform`, `standalone`), `frontend/public/icons/{icon-192.png,icon-512.png,icon-maskable-512.png,apple-touch-icon.png}`, wired in `frontend/src/app/layout.tsx`.
- **Unified Service Worker:** `frontend/public/sw-notifications.js` handles `push`, `notificationclick`, `notificationclose`, and `pushsubscriptionchange` with `event.waitUntil()`, strict relative-path deep-link sanitization, and zero caching of authenticated API data.
- **PostgreSQL Outbox & Worker:** `NotificationDeliveryWorker` in `backend/src/cloud_recommender/services/notifications/web_push_service.py` recovers pending events across restarts, offloads `pywebpush.webpush()` to `asyncio.to_thread()`, deactivates `404`/`410` subscriptions, and honors `Retry-After`.

