# Mobile & Desktop Web Push Testing Guide

> **Date:** 1 December 2026

---

## 1. Windows (Chrome / Edge on `http://localhost:3000`)

1. Start backend (`uvicorn`) and frontend (`next dev`).
2. Open `http://localhost:3000` in Chrome or Edge.
3. Click the floating notification bell → **Push & Devices** → **Enable Notifications** (approve browser prompt).
4. Click **Schedule Test in 10 Seconds** (synthetic scenario: `$40 -> $75` vs `$50` budget) and minimize or close the tab.
5. Verify Windows Action Center displays **Budget Threshold Exceeded — Test** and clicking it focuses/opens the FinOps Cost & Waste view.

---

## 2. Mobile Physical Devices (Android & iPhone iOS 16.4+)

- **Secure Context Requirement:** Physical phones cannot reach `localhost:3000` as `localhost` and Web Push requires a trusted **HTTPS** origin (organization-approved HTTPS deployment, internal HTTPS dev server, or explicitly authorized tunnel).
- **Android (Chrome):** Open the approved HTTPS URL → **Push & Devices** → **Enable Notifications** → test foreground, background, tab closed, and lock screen.
- **iPhone / iPad (iOS 16.4+):** Open in **Safari** → **Share** → **Add to Home Screen** → launch **FinOps** from Home Screen → **Enable Notifications**.
## 3. Responsive Bottom-Sheet UI (Phase R1)

- On viewports `< 640px`, tapping the floating notification bell (`48×48px`, positioned safely above the bottom home indicator) opens the **FinOps Notification Simulator** as a full-width bottom sheet (`max-h-[88dvh]`, `pb-safe`) with `44×44px` **Push & Devices** / **Local Simulator** tabs and close/minimize controls.
- When scrolled `>= 420px` down any page, the global **Scroll-to-Top** button appears directly above the notification bell without overlapping it.
- Phase D9 Access Request events (request raised, approved, rejected, access verified) reuse the Phase N1 Web Push outbox and deep-link directly to `/?view=access-requests&requestId=<id>` without exposing sensitive workload details on lock screens.


