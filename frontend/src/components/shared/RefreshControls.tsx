"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  RotateCcw,
  Save,
  SlidersHorizontal,
} from "lucide-react";
import {
  CustomerRefreshSettings,
  CustomerRefreshSettingsUpdate,
  getRefreshHistory,
  getRefreshSettings,
  pauseRefresh,
  RefreshHistoryItem,
  RefreshUiState,
  resetRefreshSettings,
  resumeRefresh,
  updateRefreshSettings,
} from "@/lib/api";

export interface RefreshButtonProps {
  onClick: () => void | Promise<void>;
  isRefreshing?: boolean;
  label?: string;
  size?: "sm" | "md";
  lastUpdatedAt?: string | null;
  nextScheduledAt?: string | null;
  autoRefreshEnabled?: boolean;
  error?: string | null;
  statusMessage?: string | null;
  testId?: string;
  className?: string;
}

export function RefreshButton({
  onClick,
  isRefreshing = false,
  label = "Refresh Now",
  size = "sm",
  lastUpdatedAt,
  nextScheduledAt,
  autoRefreshEnabled = true,
  error,
  statusMessage,
  testId,
  className = "",
}: RefreshButtonProps) {
  const pad = size === "sm" ? "px-2.5 py-1 text-xs" : "px-3.5 py-2 text-sm";
  return (
    <div className={`inline-flex flex-wrap items-center gap-2 ${className}`}>
      <button
        type="button"
        onClick={() => void onClick()}
        disabled={isRefreshing}
        data-testid={testId || "refresh-now-btn"}
        aria-label={label}
        className={`inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white font-medium text-slate-700 shadow-sm transition-colors hover:bg-slate-50 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-60 ${pad}`}
      >
        <RefreshCw className={`h-3.5 w-3.5 ${isRefreshing ? "animate-spin text-blue-600" : ""}`} />
        <span>{isRefreshing ? "Refreshing..." : label}</span>
      </button>
      {(lastUpdatedAt || nextScheduledAt) && (
        <DataFreshnessBadge
          lastUpdatedAt={lastUpdatedAt}
          nextScheduledAt={nextScheduledAt}
          autoRefreshEnabled={autoRefreshEnabled}
        />
      )}
      {error && (
        <span
          role="alert"
          className="inline-flex items-center gap-1 rounded-md bg-red-50 px-2 py-0.5 text-xs text-red-700"
        >
          <AlertCircle className="h-3 w-3" />
          {error}
        </span>
      )}
      {!error && statusMessage && (
        <span className="inline-flex items-center gap-1 text-xs text-emerald-700">
          <CheckCircle2 className="h-3 w-3" />
          {statusMessage}
        </span>
      )}
    </div>
  );
}

export function DataFreshnessBadge({
  lastUpdatedAt,
  nextScheduledAt,
  autoRefreshEnabled = true,
  refreshState = "ACTIVE",
}: {
  lastUpdatedAt?: string | null;
  nextScheduledAt?: string | null;
  autoRefreshEnabled?: boolean;
  refreshState?: RefreshUiState;
}) {
  const updatedText = lastUpdatedAt
    ? new Date(lastUpdatedAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : "—";
  const nextText =
    refreshState === "ACTIVE" && autoRefreshEnabled && nextScheduledAt
      ? new Date(nextScheduledAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
      : null;

  return (
    <span className="inline-flex items-center gap-1.5 rounded-md bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600">
      <Clock className="h-3 w-3 text-slate-400" />
      <span>Updated {updatedText}</span>
      {nextText ? (
        <span className="text-slate-400">· Next {nextText}</span>
      ) : refreshState === "PAUSED_INACTIVE" ? (
        <span className="text-amber-600">· Paused (inactive)</span>
      ) : !autoRefreshEnabled || refreshState === "PAUSED_MANUALLY" ? (
        <span className="text-amber-600">· Auto-refresh paused</span>
      ) : null}
    </span>
  );
}

export function RefreshStatusIndicator({
  isRefreshing,
  connectedSse,
}: {
  isRefreshing: boolean;
  connectedSse: boolean;
}) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-slate-500">
      <span
        className={`h-2 w-2 rounded-full ${
          isRefreshing ? "animate-pulse bg-blue-500" : connectedSse ? "bg-emerald-500" : "bg-amber-400"
        }`}
      />
      <span>{isRefreshing ? "Syncing" : connectedSse ? "Live sync connected" : "Polling sync"}</span>
    </span>
  );
}

const INTERVAL_OPTIONS: { label: string; value: number }[] = [
  { label: "5 minutes", value: 300 },
  { label: "10 minutes", value: 600 },
  { label: "15 minutes", value: 900 },
  { label: "30 minutes", value: 1800 },
  { label: "1 hour", value: 3600 },
  { label: "2 hours", value: 7200 },
  { label: "4 hours", value: 14400 },
  { label: "6 hours", value: 21600 },
  { label: "12 hours", value: 43200 },
  { label: "24 hours", value: 86400 },
  { label: "Manual only", value: 0 },
];

export function RefreshSettingsPanel({ onSaved }: { onSaved?: () => void }) {
  const [settings, setSettings] = useState<CustomerRefreshSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const s = await getRefreshSettings();
      setSettings(s);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load refresh settings");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSave = async () => {
    if (!settings) return;
    setSaving(true);
    setError(null);
    setBanner(null);
    try {
      const payload: CustomerRefreshSettingsUpdate = {
        auto_refresh_enabled: settings.auto_refresh_enabled,
        default_interval_seconds: settings.default_interval_seconds,
        cost_billing_interval_seconds: settings.cost_billing_interval_seconds,
        token_telemetry_interval_seconds: settings.token_telemetry_interval_seconds,
        dbu_interval_seconds: settings.dbu_interval_seconds,
        inventory_interval_seconds: settings.inventory_interval_seconds,
        metrics_interval_seconds: settings.metrics_interval_seconds,
        optimization_interval_seconds: settings.optimization_interval_seconds,
        refresh_on_login: settings.refresh_on_login,
      };
      const updated = await updateRefreshSettings(payload);
      setSettings(updated);
      setBanner("Refresh settings saved and applied immediately.");
      onSaved?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save settings");
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    setSaving(true);
    setError(null);
    try {
      const updated = await resetRefreshSettings();
      setSettings(updated);
      setBanner("Reset to deployment defaults.");
      onSaved?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reset settings");
    } finally {
      setSaving(false);
    }
  };

  const handlePauseToggle = async () => {
    if (!settings) return;
    setSaving(true);
    try {
      const updated = settings.paused_until ? await resumeRefresh() : await pauseRefresh(60);
      setSettings(updated);
      setBanner(updated.paused_until ? "Auto-refresh paused for 60 minutes." : "Auto-refresh resumed.");
      onSaved?.();
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return <div className="p-4 text-sm text-slate-500">Loading refresh configuration...</div>;
  }
  if (!settings) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">
        {error || "Unable to load refresh settings."}
      </div>
    );
  }

  return (
    <div className="space-y-6 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-100 pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-semibold text-slate-900">Data Refresh &amp; Synchronization</h3>
            <span
              data-testid="refresh-state-badge"
              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
                settings.refresh_state === "ACTIVE"
                  ? "bg-emerald-50 text-emerald-700"
                  : settings.refresh_state === "CATCHING_UP" || settings.refresh_state === "REFRESHING"
                    ? "bg-blue-50 text-blue-700"
                    : settings.refresh_state === "FAILED" || settings.refresh_state === "PERMISSION_BLOCKED"
                      ? "bg-red-50 text-red-700"
                      : "bg-amber-50 text-amber-700"
              }`}
            >
              {settings.refresh_state}
            </span>
          </div>
          <p className="text-xs text-slate-500">
            Refresh while application is active ({settings.refresh_mode}) · Active sessions:{" "}
            {settings.active_sessions_count}
            {settings.refresh_state === "ACTIVE" && settings.next_scheduled_refresh_at
              ? ` · Next refresh ${new Date(settings.next_scheduled_refresh_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`
              : ""}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void handlePauseToggle()}
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            {settings.paused_until ? (
              <>
                <PlayCircle className="h-3.5 w-3.5 text-emerald-600" />
                Resume Auto-Refresh
              </>
            ) : (
              <>
                <PauseCircle className="h-3.5 w-3.5 text-amber-600" />
                Pause 1h
              </>
            )}
          </button>
          <button
            type="button"
            onClick={() => void handleReset()}
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Reset Defaults
          </button>
          <button
            type="button"
            onClick={() => void handleSave()}
            disabled={saving}
            data-testid="save-refresh-settings-btn"
            className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-60"
          >
            <Save className="h-3.5 w-3.5" />
            {saving ? "Saving..." : "Save Settings"}
          </button>
        </div>
      </div>

      {banner && (
        <div className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800">{banner}</div>
      )}
      {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{error}</div>}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <label className="flex items-center justify-between rounded-lg border border-slate-200 p-3">
          <div>
            <div className="text-sm font-medium text-slate-800">Automatic Refresh</div>
            <div className="text-xs text-slate-500">Background worker polling</div>
          </div>
          <input
            type="checkbox"
            checked={settings.auto_refresh_enabled}
            onChange={(e) =>
              setSettings({ ...settings, auto_refresh_enabled: e.target.checked })
            }
            className="h-4 w-4 accent-blue-600"
          />
        </label>

        <label className="flex items-center justify-between rounded-lg border border-slate-200 p-3">
          <div>
            <div className="text-sm font-medium text-slate-800">Refresh Stale Data on Login</div>
            <div className="text-xs text-slate-500">Show stored data first, sync delta</div>
          </div>
          <input
            type="checkbox"
            checked={settings.refresh_on_login}
            onChange={(e) => setSettings({ ...settings, refresh_on_login: e.target.checked })}
            className="h-4 w-4 accent-blue-600"
          />
        </label>

        <label className="block rounded-lg border border-slate-200 p-3">
          <div className="mb-1 text-xs font-medium text-slate-700">Default Customer Interval</div>
          <select
            value={settings.default_interval_seconds}
            onChange={(e) =>
              setSettings({ ...settings, default_interval_seconds: Number(e.target.value) })
            }
            className="w-full rounded-md border border-slate-200 px-2 py-1 text-sm text-slate-800"
          >
            {INTERVAL_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div>
        <button
          type="button"
          onClick={() => setShowAdvanced((v) => !v)}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-blue-600 hover:text-blue-700"
        >
          <SlidersHorizontal className="h-3.5 w-3.5" />
          {showAdvanced ? "Hide Advanced Source Intervals" : "Show Advanced Source Intervals"}
        </button>

        {showAdvanced && (
          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {(
              [
                ["cost_billing_interval_seconds", "Cost & Billing"],
                ["token_telemetry_interval_seconds", "AI Token Telemetry"],
                ["dbu_interval_seconds", "DBU Consumption"],
                ["inventory_interval_seconds", "Cloud Resource Inventory"],
                ["metrics_interval_seconds", "Performance Metrics"],
                ["optimization_interval_seconds", "Optimization Evaluation"],
              ] as const
            ).map(([field, title]) => (
              <label key={field} className="block rounded-lg border border-slate-200 p-3">
                <div className="mb-1 text-xs font-medium text-slate-700">{title}</div>
                <select
                  value={settings[field]}
                  onChange={(e) =>
                    setSettings({ ...settings, [field]: Number(e.target.value) })
                  }
                  className="w-full rounded-md border border-slate-200 px-2 py-1 text-sm text-slate-800"
                >
                  {INTERVAL_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

export function RefreshHistoryTable() {
  const [items, setItems] = useState<RefreshHistoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [providerFilter, setProviderFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");

  const loadHistory = useCallback(async () => {
    setLoading(true);
    try {
      const rows = await getRefreshHistory({
        provider: providerFilter || undefined,
        status: statusFilter || undefined,
        limit: 50,
      });
      setItems(rows);
    } catch {
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, [providerFilter, statusFilter]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  return (
    <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-slate-900">Synchronization History</h3>
          <p className="text-xs text-slate-500">
            Audit trail of scheduled, manual, login, and backfill refreshes.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={providerFilter}
            onChange={(e) => setProviderFilter(e.target.value)}
            className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-700"
          >
            <option value="">All providers</option>
            <option value="aws">AWS</option>
            <option value="azure">Azure</option>
            <option value="databricks">Databricks</option>
            <option value="multicloud">Multicloud</option>
          </select>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-700"
          >
            <option value="">All statuses</option>
            <option value="COMPLETED">Completed</option>
            <option value="FAILED">Failed</option>
            <option value="BLOCKED_PERMISSION">Permission Blocked</option>
          </select>
          <RefreshButton
            onClick={loadHistory}
            isRefreshing={loading}
            label="Refresh History"
            testId="refresh-history-btn"
          />
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
          <thead className="bg-slate-50 text-slate-600">
            <tr>
              <th className="px-3 py-2 font-medium">Completed</th>
              <th className="px-3 py-2 font-medium">Provider</th>
              <th className="px-3 py-2 font-medium">Source</th>
              <th className="px-3 py-2 font-medium">Trigger</th>
              <th className="px-3 py-2 font-medium">Status</th>
              <th className="px-3 py-2 font-medium text-right">Duration</th>
              <th className="px-3 py-2 font-medium text-right">Fetched / Ins / Dup</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 text-slate-700">
            {items.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-3 py-6 text-center text-slate-400">
                  {loading ? "Loading synchronization history..." : "No refresh runs recorded yet."}
                </td>
              </tr>
            ) : (
              items.map((row) => (
                <tr key={row.id} className="hover:bg-slate-50">
                  <td className="whitespace-nowrap px-3 py-2">
                    {row.completed_at
                      ? new Date(row.completed_at).toLocaleString()
                      : row.started_at
                        ? new Date(row.started_at).toLocaleString()
                        : "—"}
                  </td>
                  <td className="px-3 py-2 capitalize">{row.provider}</td>
                  <td className="px-3 py-2 font-mono">{row.data_source}</td>
                  <td className="px-3 py-2">{row.trigger_type}</td>
                  <td className="px-3 py-2">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                        row.status === "COMPLETED"
                          ? "bg-emerald-50 text-emerald-700"
                          : row.status === "FAILED"
                            ? "bg-red-50 text-red-700"
                            : "bg-amber-50 text-amber-700"
                      }`}
                    >
                      {row.status}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-right">
                    {row.duration_ms != null ? `${row.duration_ms} ms` : "—"}
                  </td>
                  <td className="px-3 py-2 text-right">
                    {row.records_fetched} / {row.records_inserted} / {row.duplicates_excluded}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
