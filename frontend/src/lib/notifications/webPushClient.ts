/**
 * Cross-Platform Web Push Client (Phase N1)
 * Uses feature detection (ServiceWorker, PushManager, Notification, SecureContext, Standalone)
 * and registers device PushSubscriptions with the authenticated FastAPI backend.
 */

import {
  getPushConfig,
  subscribePushDevice,
  WebPushConfig,
  WebPushSubscriptionItem,
} from "@/lib/api";

export type SystemNotificationStatus =
  | "enabled"
  | "permission_required"
  | "blocked_by_browser"
  | "installation_required"
  | "secure_connection_required"
  | "unsupported_browser"
  | "temporarily_unavailable";

export function urlBase64ToUint8Array(base64String: string): Uint8Array {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; ++i) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

export function isStandalonePwa(): boolean {
  if (typeof window === "undefined") return false;
  const nav = window.navigator as Navigator & { standalone?: boolean };
  return Boolean(
    nav.standalone || window.matchMedia?.("(display-mode: standalone)").matches
  );
}

export function detectIosSafariNeedsInstall(): boolean {
  if (typeof window === "undefined") return false;
  const nav = window.navigator;
  const isTouchApple =
    /iPad|iPhone|iPod/.test(nav.userAgent) ||
    (nav.platform === "MacIntel" && nav.maxTouchPoints > 1);
  return isTouchApple && !isStandalonePwa() && !("PushManager" in window);
}

export async function getUnifiedServiceWorkerRegistration(): Promise<ServiceWorkerRegistration | null> {
  if (typeof window === "undefined" || !("serviceWorker" in navigator)) return null;
  try {
    const existing = await navigator.serviceWorker.getRegistration("/");
    if (existing) return existing;
    return await navigator.serviceWorker.register("/sw-notifications.js", { scope: "/" });
  } catch {
    return null;
  }
}

export async function hasActiveServerPushSubscription(): Promise<boolean> {
  const reg = await getUnifiedServiceWorkerRegistration();
  if (!reg || !("pushManager" in reg)) return false;
  try {
    const sub = await reg.pushManager.getSubscription();
    return Boolean(sub);
  } catch {
    return false;
  }
}

export async function evaluateNotificationStatus(
  config?: WebPushConfig | null
): Promise<{
  status: SystemNotificationStatus;
  subscribedOnThisDevice: boolean;
}> {
  if (typeof window === "undefined") {
    return { status: "unsupported_browser", subscribedOnThisDevice: false };
  }
  if (
    !window.isSecureContext &&
    window.location.hostname !== "localhost" &&
    window.location.hostname !== "127.0.0.1"
  ) {
    return { status: "secure_connection_required", subscribedOnThisDevice: false };
  }
  if (detectIosSafariNeedsInstall()) {
    return { status: "installation_required", subscribedOnThisDevice: false };
  }
  if (
    !("Notification" in window) ||
    !("serviceWorker" in navigator) ||
    !("PushManager" in window)
  ) {
    return { status: "unsupported_browser", subscribedOnThisDevice: false };
  }
  if (Notification.permission === "denied") {
    return { status: "blocked_by_browser", subscribedOnThisDevice: false };
  }
  if (config && (!config.enabled || !config.configured || !config.public_key)) {
    return { status: "temporarily_unavailable", subscribedOnThisDevice: false };
  }

  const active = await hasActiveServerPushSubscription();
  if (Notification.permission === "granted" && active) {
    return { status: "enabled", subscribedOnThisDevice: true };
  }
  return { status: "permission_required", subscribedOnThisDevice: active };
}

function detectDeviceSummary(): {
  device_label: string;
  browser_name: string;
  os_name: string;
} {
  const ua = typeof navigator !== "undefined" ? navigator.userAgent : "";
  const browser = ua.includes("Edg/")
    ? "Edge"
    : ua.includes("Chrome/")
      ? "Chrome"
      : ua.includes("Firefox/")
        ? "Firefox"
        : ua.includes("Safari/")
          ? "Safari"
          : "Browser";
  const os = ua.includes("Windows")
    ? "Windows"
    : ua.includes("Android")
      ? "Android"
      : /iPhone|iPad|iPod/.test(ua)
        ? "iOS"
        : ua.includes("Mac")
          ? "macOS"
          : "Desktop";
  return {
    device_label: `${browser} on ${os}`,
    browser_name: browser,
    os_name: os,
  };
}

export async function enableWebPushForCurrentDevice(
  preloadedConfig?: WebPushConfig | null
): Promise<WebPushSubscriptionItem> {
  const config = preloadedConfig || (await getPushConfig());
  if (!config.enabled || !config.configured || !config.public_key) {
    throw new Error("Server Web Push is currently unavailable.");
  }

  const reg = await getUnifiedServiceWorkerRegistration();
  if (!reg) {
    throw new Error("Service worker registration is unavailable in this browser.");
  }

  // Request permission within the deliberate user gesture
  const perm = await Notification.requestPermission();
  if (perm !== "granted") {
    throw new Error("Notification permission was not granted.");
  }

  let sub = await reg.pushManager.getSubscription();
  if (!sub) {
    const keyBytes = urlBase64ToUint8Array(config.public_key);
    sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: keyBytes.buffer as ArrayBuffer,
    });
  }

  const raw = sub.toJSON();
  if (!raw.endpoint || !raw.keys?.p256dh || !raw.keys?.auth) {
    throw new Error("Browser returned an incomplete push subscription.");
  }

  const meta = detectDeviceSummary();
  return await subscribePushDevice({
    endpoint: raw.endpoint,
    keys: {
      p256dh: raw.keys.p256dh,
      auth: raw.keys.auth,
    },
    ...meta,
  });
}

export async function disableWebPushForCurrentDevice(): Promise<void> {
  const reg = await getUnifiedServiceWorkerRegistration();
  if (!reg) return;
  const sub = await reg.pushManager.getSubscription();
  if (sub) {
    await sub.unsubscribe();
  }
}

