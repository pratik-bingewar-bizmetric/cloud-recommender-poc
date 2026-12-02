# Responsive Notification UI Report (Phase R1)

> **Date:** 2 December 2026  
> **Builds Upon:** Phase N1 Cross-Platform Web Push Notifications

---

## 1. Notification Surfaces Upgraded

| Component | Mobile (`< 640px`) Behavior | Desktop (`>= 640px`) Behavior |
| :--- | :--- | :--- |
| **`FloatingNotificationButton.tsx`** | `48×48px` (`min-w-[48px] min-h-[48px]`), `right-4`, bottom offset `calc(1.25rem + env(safe-area-inset-bottom, 0px))` (`z-40`). | `right-6`, anchored cleanly below `ScrollToTopButton` (`calc(5.25rem + env(safe-area-inset-bottom, 0px))`). |
| **`NotificationSimulatorPanel.tsx`** | Full-width bottom sheet (`inset-x-0 bottom-0 w-full max-h-[88dvh] rounded-t-2xl pb-safe`) with `44×44px` minimize/close controls and `min-h-[44px]` **Push & Devices** / **Local Simulator** tabs. | `420px`-wide floating popover (`sm:bottom-6 sm:right-6 sm:w-[420px] sm:rounded-2xl`). |
| **`SpendingAlertDetailModal.tsx`** | Bottom-sheet modal (`items-end`, `rounded-t-2xl`, `max-h-[92dvh]`, `pb-safe`) with `44×44px` close button. | Centered `max-w-lg` alert dialog (`sm:items-center sm:rounded-2xl`). |
| **`NotificationSettingsPanel.tsx`** | Embedded inside `NotificationSimulatorPanel`; inherits full-width mobile bottom sheet scrolling and `pb-safe` spacing. | Embedded inside `420px` popover. |

---

## 2. Preservation of Phase N1 Functionality

All Phase N1 capabilities remain intact:
- VAPID public key config (`/api/v1/notifications/push/config`)
- Device registration, multi-device subscription management, and `Schedule Test in 10 Seconds`
- Service worker (`public/sw-notifications.js`) and PWA manifest (`public/manifest.webmanifest`)
- PostgreSQL `push_subscriptions` and `notification_outbox` persistence

