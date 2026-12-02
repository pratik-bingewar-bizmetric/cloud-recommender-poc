"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Bell,
  Check,
  Clock,
  Laptop,
  Send,
  ShieldAlert,
  Smartphone,
  Trash2,
  X,
} from "lucide-react";
import {
  cancelScheduledPushTest,
  deletePushSubscription,
  getNotificationHistory,
  getNotificationPreferences,
  getPushConfig,
  listPushSubscriptions,
  markAllNotificationsRead,
  markNotificationRead,
  NotificationPreferences,
  PersistedNotificationEvent,
  sendOrSchedulePushTest,
  updateNotificationPreferences,
  WebPushConfig,
  WebPushSubscriptionItem,
} from "@/lib/api";
import {
  disableWebPushForCurrentDevice,
  enableWebPushForCurrentDevice,
  evaluateNotificationStatus,
  getUnifiedServiceWorkerRegistration,
  SystemNotificationStatus,
} from "@/lib/notifications/webPushClient";

const STATUS_LABELS: Record<SystemNotificationStatus, { label: string; tone: string }> = {
  enabled: { label: "Enabled", tone: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  permission_required: {
    label: "Permission required",
    tone: "bg-amber-50 text-amber-800 border-amber-200",
  },
  blocked_by_browser: {
    label: "Blocked by browser",
    tone: "bg-rose-50 text-rose-700 border-rose-200",
  },
  installation_required: {
    label: "Installation required",
    tone: "bg-sky-50 text-sky-800 border-sky-200",
  },
  secure_connection_required: {
    label: "Secure connection required",
    tone: "bg-rose-50 text-rose-700 border-rose-200",
  },
  unsupported_browser: {
    label: "Unsupported browser",
    tone: "bg-slate-100 text-slate-700 border-slate-200",
  },
  temporarily_unavailable: {
    label: "Temporarily unavailable",
    tone: "bg-slate-100 text-slate-700 border-slate-200",
  },
};

interface Props {
  onNavigate?: (destination: string) => void;
}

export function NotificationSettingsPanel({ onNavigate }: Props) {
  const [config, setConfig] = useState<WebPushConfig | null>(null);
  const [status, setStatus] = useState<SystemNotificationStatus>("permission_required");
  const [subscribedHere, setSubscribedHere] = useState(false);
  const [devices, setDevices] = useState<WebPushSubscriptionItem[]>([]);
  const [prefs, setPrefs] = useState<NotificationPreferences | null>(null);
  const [history, setHistory] = useState<PersistedNotificationEvent[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);

  const [isBusy, setIsBusy] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [scheduledEventId, setScheduledEventId] = useState<string | null>(null);
  const [countdown, setCountdown] = useState<number>(0);

  const loadAll = useCallback(async () => {
    try {
      const [cfg, subs, prefData, histData] = await Promise.all([
        getPushConfig().catch(() => null),
        listPushSubscriptions().catch(() => ({ subscriptions: [] })),
        getNotificationPreferences().catch(() => null),
        getNotificationHistory().catch(() => ({ unread_count: 0, items: [] })),
      ]);
      setConfig(cfg);
      setDevices(subs.subscriptions);
      setPrefs(prefData);
      setHistory(histData.items);
      setUnreadCount(histData.unread_count);

      // Prepare SW in advance without requesting permission
      await getUnifiedServiceWorkerRegistration();
      const evalRes = await evaluateNotificationStatus(cfg);
      setStatus(evalRes.status);
      setSubscribedHere(evalRes.subscribedOnThisDevice);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load notification settings.");
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (countdown <= 0) return;
    const t = setTimeout(() => {
      setCountdown((c) => c - 1);
      if (countdown === 1) {
        setScheduledEventId(null);
        loadAll();
      }
    }, 1000);
    return () => clearTimeout(t);
  }, [countdown, loadAll]);

  const handleEnable = async () => {
    setIsBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      await enableWebPushForCurrentDevice(config);
      setFeedback("Push notifications enabled for this device.");
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not enable push notifications.");
      const evalRes = await evaluateNotificationStatus(config);
      setStatus(evalRes.status);
    } finally {
      setIsBusy(false);
    }
  };

  const handleDisable = async () => {
    setIsBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      await disableWebPushForCurrentDevice();
      setFeedback("Push notifications disabled on this browser.");
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to disable notifications.");
    } finally {
      setIsBusy(false);
    }
  };

  const handleSendTest = async (delaySeconds: number) => {
    setIsBusy(true);
    setErrorMsg(null);
    setFeedback(null);
    try {
      const res = await sendOrSchedulePushTest({
        delay_seconds: delaySeconds,
        synthetic_spending_initial: 40,
        synthetic_budget: 50,
        synthetic_spending_after: 75,
      });
      setFeedback(res.message);
      if (delaySeconds > 0 && res.status === "scheduled") {
        setScheduledEventId(res.event_id);
        setCountdown(delaySeconds);
      } else {
        await loadAll();
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Test notification failed.");
    } finally {
      setIsBusy(false);
    }
  };

  const handleCancelScheduled = async () => {
    if (!scheduledEventId) return;
    setIsBusy(true);
    try {
      await cancelScheduledPushTest(scheduledEventId);
      setScheduledEventId(null);
      setCountdown(0);
      setFeedback("Scheduled test notification cancelled.");
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not cancel scheduled test.");
    } finally {
      setIsBusy(false);
    }
  };

  const handleRemoveDevice = async (id: string) => {
    setIsBusy(true);
    try {
      await deletePushSubscription(id);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to remove device.");
    } finally {
      setIsBusy(false);
    }
  };

  const handlePrefToggle = async (patch: Partial<NotificationPreferences>) => {
    try {
      const updated = await updateNotificationPreferences(patch);
      setPrefs(updated);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update preferences.");
    }
  };

  const statusMeta = STATUS_LABELS[status];

  return (
    <div className="space-y-4 text-xs">
      {/* Status & Enablement */}
      <div className="p-3.5 rounded-lg border border-slate-200 bg-white space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="font-semibold text-slate-900 flex items-center gap-1.5">
            <Bell className="w-3.5 h-3.5 text-slate-700" />
            <span>Cross-Platform Push Status</span>
          </div>
          <span className={`px-2 py-0.5 rounded border text-[11px] font-medium ${statusMeta.tone}`}>
            {statusMeta.label}
          </span>
        </div>

        <div className="text-[11px] text-slate-600">
          Current device: <strong>{subscribedHere ? "Registered for background push" : "Not registered"}</strong>
        </div>

        {status === "installation_required" && (
          <div className="p-2.5 rounded bg-sky-50 border border-sky-200 text-[11px] text-sky-900">
            <strong>iOS Setup:</strong> Open in Safari → Share → Add to Home Screen → Open as Web App → Launch FinOps → Enable notifications.
          </div>
        )}

        {status === "blocked_by_browser" && (
          <div className="p-2.5 rounded bg-rose-50 border border-rose-200 text-[11px] text-rose-800 flex items-start gap-1.5">
            <ShieldAlert className="w-3.5 h-3.5 shrink-0 mt-0.5" />
            <span>
              Browser permission is blocked. Open your browser&apos;s site lock icon → Permissions → Allow Notifications, then reload.
            </span>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2 pt-1">
          {!subscribedHere ? (
            <button
              type="button"
              onClick={handleEnable}
              disabled={
                isBusy ||
                status === "blocked_by_browser" ||
                status === "unsupported_browser" ||
                status === "secure_connection_required" ||
                status === "temporarily_unavailable"
              }
              className="min-h-[44px] sm:min-h-[36px] px-3 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white font-semibold disabled:opacity-40"
            >
              Enable Notifications
            </button>
          ) : (
            <button
              type="button"
              onClick={handleDisable}
              disabled={isBusy}
              className="min-h-[44px] sm:min-h-[36px] px-3 py-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 font-semibold"
            >
              Disable Notifications
            </button>
          )}
          <button
            type="button"
            onClick={() => handleSendTest(0)}
            disabled={isBusy}
            className="min-h-[44px] sm:min-h-[36px] px-2.5 py-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-800 font-semibold flex items-center gap-1"
          >
            <Send className="w-3 h-3" />
            <span>Send Test Notification</span>
          </button>
          {scheduledEventId ? (
            <button
              type="button"
              onClick={handleCancelScheduled}
              className="min-h-[44px] sm:min-h-[36px] px-2.5 py-2 rounded-lg border border-rose-200 bg-rose-50 text-rose-700 font-semibold flex items-center gap-1"
            >
              <X className="w-3 h-3" />
              <span>Cancel ({countdown}s)</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={() => handleSendTest(10)}
              disabled={isBusy}
              className="min-h-[44px] sm:min-h-[36px] px-2.5 py-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-800 font-semibold flex items-center gap-1"
            >
              <Clock className="w-3 h-3" />
              <span>Schedule Test in 10 Seconds</span>
            </button>
          )}
        </div>

        {feedback && <div className="text-[11px] text-emerald-700 font-medium">{feedback}</div>}
        {errorMsg && <div className="text-[11px] text-rose-700 font-medium">{errorMsg}</div>}
      </div>

      {/* Registered Devices */}
      <div className="p-3.5 rounded-lg border border-slate-200 bg-white space-y-2">
        <div className="font-semibold text-slate-900">
          Registered Devices ({devices.filter((d) => d.enabled).length})
        </div>
        {devices.length === 0 ? (
          <div className="text-[11px] text-slate-500">No devices registered yet.</div>
        ) : (
          <ul className="divide-y divide-slate-100">
            {devices.map((d) => (
              <li key={d.id} className="py-1.5 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  {d.os_name === "Android" || d.os_name === "iOS" ? (
                    <Smartphone className="w-3.5 h-3.5 text-slate-500 shrink-0" />
                  ) : (
                    <Laptop className="w-3.5 h-3.5 text-slate-500 shrink-0" />
                  )}
                  <div className="truncate">
                    <div className="font-medium text-slate-800 truncate">{d.device_label}</div>
                    <div className="text-[10px] text-slate-500">
                      {d.enabled ? "Active" : "Inactive"}
                      {d.last_push_status_code ? ` · HTTP ${d.last_push_status_code}` : ""}
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => handleRemoveDevice(d.id)}
                  className="p-1 rounded hover:bg-slate-100 text-slate-500"
                  aria-label={`Remove ${d.device_label}`}
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* Preferences */}
      {prefs && (
        <div className="p-3.5 rounded-lg border border-slate-200 bg-white space-y-2">
          <div className="font-semibold text-slate-900">Preferences</div>
          <div className="flex flex-wrap items-center gap-4 text-[11px] text-slate-700">
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={prefs.desktop_enabled}
                onChange={(e) => handlePrefToggle({ desktop_enabled: e.target.checked })}
              />
              <span>Desktop push</span>
            </label>
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={prefs.mobile_enabled}
                onChange={(e) => handlePrefToggle({ mobile_enabled: e.target.checked })}
              />
              <span>Mobile push</span>
            </label>
            <select
              value={prefs.minimum_severity}
              onChange={(e) =>
                handlePrefToggle({
                  minimum_severity: e.target.value as NotificationPreferences["minimum_severity"],
                })
              }
              className="border border-slate-200 rounded px-2 py-0.5 bg-white text-[11px]"
              aria-label="Minimum severity"
            >
              <option value="info">Min severity: Info</option>
              <option value="warning">Min severity: Warning</option>
              <option value="high">Min severity: High</option>
              <option value="critical">Min severity: Critical</option>
            </select>
          </div>
        </div>
      )}

      {/* Server Notification History */}
      <div className="p-3.5 rounded-lg border border-slate-200 bg-white space-y-2">
        <div className="flex items-center justify-between">
          <span className="font-semibold text-slate-900">
            Notification History ({unreadCount} unread)
          </span>
          {unreadCount > 0 && (
            <button
              type="button"
              onClick={async () => {
                await markAllNotificationsRead();
                await loadAll();
              }}
              className="text-[11px] text-slate-600 hover:text-slate-900 font-medium flex items-center gap-1"
            >
              <Check className="w-3 h-3" />
              <span>Mark all read</span>
            </button>
          )}
        </div>
        {history.length === 0 ? (
          <div className="text-[11px] text-slate-500">No server notifications recorded yet.</div>
        ) : (
          <ul className="divide-y divide-slate-100 max-h-40 overflow-y-auto">
            {history.slice(0, 10).map((ev) => (
              <li
                key={ev.id}
                onClick={async () => {
                  if (!ev.is_read) {
                    await markNotificationRead(ev.id);
                    await loadAll();
                  }
                  onNavigate?.(ev.internal_destination);
                }}
                className="py-1.5 cursor-pointer hover:bg-slate-50 rounded px-1"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className={`font-medium ${ev.is_read ? "text-slate-600" : "text-slate-900"}`}>
                    {ev.title}
                  </span>
                  <span className="text-[10px] text-slate-400">{ev.outbox_status}</span>
                </div>
                <div className="text-[11px] text-slate-500 truncate">{ev.body}</div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

