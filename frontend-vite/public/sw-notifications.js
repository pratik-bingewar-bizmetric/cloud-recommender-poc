/* eslint-disable no-restricted-globals */
/**
 * FinOps Unified Notification Service Worker (Phase N1)
 * Handles background Web Push events, local OS notification display,
 * safe internal deep-link routing, deduplication, and subscription lifecycle.
 *
 * Security:
 * - Never caches authenticated API responses, credentials, or cloud data.
 * - Rejects arbitrary external URLs supplied in push payloads.
 */

function sanitizeInternalTarget(rawTarget) {
  if (typeof rawTarget !== "string") return "/";
  const trimmed = rawTarget.trim();
  if (!trimmed.startsWith("/") || trimmed.startsWith("//") || trimmed.includes("\\")) {
    return "/";
  }
  const lower = trimmed.toLowerCase();
  if (lower.startsWith("/http:") || lower.startsWith("/https:") || lower.includes("javascript:")) {
    return "/";
  }
  return trimmed;
}

self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("push", (event) => {
  const handlePush = async () => {
    let title = "FinOps Platform Alert";
    let body = "A new cloud FinOps update is available. Open FinOps Platform to review.";
    let tag = "finops-generic";
    let targetUrl = "/";
    let category = "general";
    let severity = "info";
    let notificationId = null;

    if (event.data) {
      try {
        const parsed = event.data.json();
        if (parsed && typeof parsed === "object") {
          if (typeof parsed.title === "string" && parsed.title.trim()) {
            title = parsed.title.trim().slice(0, 140);
          }
          if (typeof parsed.body === "string" && parsed.body.trim()) {
            body = parsed.body.trim().slice(0, 280);
          }
          if (typeof parsed.tag === "string" && parsed.tag.trim()) {
            tag = parsed.tag.trim().slice(0, 128);
          }
          if (typeof parsed.category === "string") category = parsed.category;
          if (typeof parsed.severity === "string") severity = parsed.severity;
          if (typeof parsed.notification_id === "string") notificationId = parsed.notification_id;
          targetUrl = sanitizeInternalTarget(parsed.targetUrl);
        }
      } catch {
        // Malformed payload -> fall back to safe generic notification
      }
    }

    if (self.registration && "setAppBadge" in self.navigator) {
      try {
        await self.navigator.setAppBadge(1);
      } catch {
        // App badge not supported on all OS/browsers
      }
    }

    await self.registration.showNotification(title, {
      body,
      icon: "/icons/icon-192.png",
      badge: "/icons/icon-192.png",
      tag,
      renotify: false,
      requireInteraction: severity === "high" || severity === "critical",
      data: {
        notification_id: notificationId,
        category,
        severity,
        targetUrl,
      },
    });
  };

  event.waitUntil(handlePush());
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();

  const alertData = event.notification.data || {};
  const targetPath = sanitizeInternalTarget(
    alertData.targetUrl || "/?view=monitoring&tab=cost_waste&alert=spending-threshold"
  );
  const clickedAt = new Date().toISOString();

  const handleClick = async () => {
    if ("clearAppBadge" in self.navigator) {
      try {
        await self.navigator.clearAppBadge();
      } catch {
        // ignore unsupported
      }
    }

    const clientList = await self.clients.matchAll({
      type: "window",
      includeUncontrolled: true,
    });

    for (const client of clientList) {
      try {
        const clientUrl = new URL(client.url);
        if (clientUrl.origin === self.location.origin && "focus" in client) {
          await client.focus();
          client.postMessage({
            type: "FINOPS_NOTIFICATION_CLICKED",
            clickedAt,
            alertData: { ...alertData, targetUrl: targetPath },
          });
          return client;
        }
      } catch {
        // continue checking remaining clients
      }
    }

    if (self.clients.openWindow) {
      return self.clients.openWindow(targetPath);
    }
    return null;
  };

  event.waitUntil(handleClick());
});

self.addEventListener("notificationclose", () => {
  // Handled cleanly; no background network call required
});

self.addEventListener("pushsubscriptionchange", (event) => {
  const notifyClients = async () => {
    const clientList = await self.clients.matchAll({
      type: "window",
      includeUncontrolled: true,
    });
    for (const client of clientList) {
      client.postMessage({
        type: "FINOPS_PUSH_SUBSCRIPTION_CHANGED",
        oldEndpoint: event.oldSubscription ? event.oldSubscription.endpoint : null,
      });
    }
  };
  event.waitUntil(notifyClients());
});
