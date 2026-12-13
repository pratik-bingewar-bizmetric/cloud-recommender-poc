# Windows Native Notification Automatic Trigger & Click-to-Open Report

> **Date:** 1 December 2026  
> **Repository:** `cloud-recommender-poc`  
> **Status:** Implementation, Lint, Typecheck, Build & 23/23 Automated Unit Tests Verified (Manual Windows Chrome/Edge + Excel Desktop Demo Verification Ready)

---

## 1. Executive Summary

Extended the existing floating **FinOps Notification Simulator** to support an automatic **10-second Windows native desktop notification test** with background-safe absolute-timestamp countdown, Service Worker `notificationclick` focus routing, page-based `Notification.onclick` fallback, and an in-application **Spending Threshold Exceeded** alert detail modal.

---

## 2. Exact Modified & Created Files

| File | Change Type | Purpose |
| :--- | :---: | :--- |
| `frontend/public/sw-notifications.js` | **Created** | Service Worker handling `notificationclick` (`event.waitUntil`, `clients.matchAll`, `WindowClient.focus()`, `postMessage`, `clients.openWindow` fallback) without opening duplicate tabs |
| `frontend/src/types/notifications.ts` | **Modified** | Added `AutomaticTestLifecycleState`, `SpendingAlertDetail`, and automatic test `SimulatorEventType` values |
| `frontend/src/lib/notifications/browserNotificationService.ts` | **Modified** | Added `registerNotificationServiceWorker()` and `sendSpendingThresholdAlert()` (Service Worker + page Notification fallback) |
| `frontend/src/lib/notifications/useThresholdSimulation.ts` | **Modified** | Added `calculateBreachedSpending()`, 10-second absolute-timestamp countdown (`Date.now()` + `visibilitychange`), duplicate-timer guards, SW message listener, cancel/reset controls |
| `frontend/src/components/notifications/SpendingAlertDetailModal.tsx` | **Created** | Polished in-app **Spending Threshold Exceeded** detail modal with simulation indicator, financial metrics, timestamps, and **View Cost & Waste** / **Dismiss** / **Run Test Again** actions |
| `frontend/src/components/notifications/NotificationSimulatorPanel.tsx` | **Modified** | Added **Start 10-Second Notification Test**, `$50`/`$40` spending inputs, live countdown, lifecycle status badge, **Cancel Test**, **Reset Test** |
| `frontend/src/components/notifications/NotificationSimulator.tsx` | **Modified** | Wired automatic test props, `SpendingAlertDetailModal`, and `?view=monitoring&tab=cost_waste` navigation |
| `frontend/test/notification-simulator.test.ts` | **Modified** | Added 5 new unit tests covering spending calculation, native payload, Service Worker `showNotification`, `notification.onclick` focus, and permission-denied fail-closed |

---

## 3. Automated Verification Results (Mocked Browser & SW APIs)

> **Important Distinction:** Automated tests below verify timer math, permission gates, Service Worker registration/dispatch, `notificationclick` / `window.focus()` calls, and UI build integrity under mocked browser globals. Actual Windows 11 Action Center toast rendering and foreground window switching from Microsoft Excel require manual desktop verification in Chrome and Edge.

| Check | Command | Result |
| :--- | :--- | :--- |
| **Notification Unit Tests** | `node node_modules/sucrase/bin/sucrase-node test/notification-simulator.test.ts` | **23 passed, 0 failed** |
| **Frontend ESLint** | `npm --prefix frontend run lint` | **PASSED** (0 errors, 0 warnings) |
| **Frontend TypeScript** | `npm --prefix frontend run typecheck` | **PASSED** (`tsc --noEmit` clean) |
| **Frontend Production Build** | `npm --prefix frontend run build` | **PASSED** |

---

## 4. Known Browser & Windows Limitations

1. **Windows Focus Assist / Do Not Disturb:** If Windows Focus Assist (DND) or Chrome/Edge site notification permissions are disabled, Windows suppresses visible desktop banners even though the browser API call succeeds.
2. **Foreground Window Focus Policies:** Both `WindowClient.focus()` (Service Worker) and `window.focus()` (page Notification) request foreground activation from Windows; depending on Windows foreground lock timeout or browser security flags, Windows may flash the taskbar icon instead of raising a minimized window immediately.
3. **Closed-Browser / Suspended-Page Scope:** The 10-second simulation uses a client-side absolute timestamp (`Date.now()`) while the browser tab remains open (active, backgrounded, or minimized). Fully closed browsers or OS-suspended tabs without paid Web Push servers are outside the scope of this local POC simulation.
4. **Manual Desktop Verification Status:** Chrome and Microsoft Edge live desktop verification with Microsoft Excel in the foreground is **Pending Manual Execution** by the presenter using the recording steps below.

---

## 5. Step-by-Step Management Demo Recording Instructions

1. Ensure Windows **Notifications** are **On** and **Focus Assist / Do Not Disturb** is **Off** (or Chrome/Edge is allowed).
2. Start the frontend (`npm --prefix frontend run dev` or production build) and open the FinOps app in **Google Chrome** or **Microsoft Edge**.
3. Click the floating **Notification Simulator** bell button (bottom-right).
4. Click **Enable Desktop Notifications** if permission is not yet `granted` and click **Allow** in the browser prompt.
5. In the **10-Second Automatic Spending Test** card, confirm **Spending Threshold ($)** is `50` and **Simulated Spending ($)** is `40`.
6. Click **Start 10-Second Notification Test**. Confirm the `10s` countdown begins.
7. Immediately switch to **Microsoft Excel** (keep Excel in the foreground; optionally test a second run with the browser minimized).
8. Wait ~10 seconds: the Windows native desktop toast **Spending Threshold Exceeded** (`Current spending: $75 | Threshold: $50`) appears in the bottom-right corner.
9. Click the Windows notification toast: the FinOps browser window is brought forward (or activated), and the **Spending Threshold Exceeded** detail modal opens showing `$75` vs `$50` (`+$25`, `+50%`), trigger/click timestamps, and the **View Cost & Waste** button.
10. Click **View Cost & Waste** to navigate directly to the FinOps Cost & Waste view, and verify **Notification History** recorded both the trigger and click events.

