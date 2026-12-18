"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Bell,
  Calculator,
  CheckCircle2,
  Cpu,
  ExternalLink,
  Loader2,
  LogOut,
  Mail,
  RefreshCw,
  Settings,
  ShieldCheck,
} from "lucide-react";
import {
  disconnectMicrosoftAccount,
  getMicrosoftAccountStatus,
  initiateMicrosoftLogin,
} from "@/lib/api";
import type { MicrosoftAccountStatusResponse } from "@/types/accessRequests";
import { RefreshHistoryTable, RefreshSettingsPanel } from "@/components/shared/RefreshControls";

export type SettingsSection = "general" | "microsoft-account" | "notifications" | "data-refresh";

interface SettingsViewProps {
  initialSection?: SettingsSection;
  backendStatus: "checking" | "online" | "offline";
  targetRegion: string;
  onOpenPushNotifications?: () => void;
  onReturnToPendingResource?: () => void;
}

const MicrosoftLogo: React.FC<{ className?: string }> = ({ className = "w-5 h-5" }) => (
  <svg viewBox="0 0 21 21" className={className} aria-hidden="true">
    <rect x="1" y="1" width="9" height="9" fill="#f25022" />
    <rect x="11" y="1" width="9" height="9" fill="#7fba00" />
    <rect x="1" y="11" width="9" height="9" fill="#00a4ef" />
    <rect x="11" y="11" width="9" height="9" fill="#ffb900" />
  </svg>
);

export const SettingsView: React.FC<SettingsViewProps> = ({
  initialSection = "general",
  backendStatus,
  targetRegion,
  onOpenPushNotifications,
  onReturnToPendingResource,
}) => {
  const [activeSection, setActiveSection] = useState<SettingsSection>(initialSection);
  const [msStatus, setMsStatus] = useState<MicrosoftAccountStatusResponse | null>(null);
  const [loadingMs, setLoadingMs] = useState<boolean>(true);
  const [actionBusy, setActionBusy] = useState<boolean>(false);
  const [banner, setBanner] = useState<{ tone: "info" | "success" | "error"; text: string } | null>(
    null
  );

  const loadMsStatus = useCallback(async () => {
    setLoadingMs(true);
    try {
      const res = await getMicrosoftAccountStatus();
      setMsStatus(res);
    } catch (err) {
      setBanner({
        tone: "error",
        text: err instanceof Error ? err.message : "Unable to load Microsoft account status.",
      });
    } finally {
      setLoadingMs(false);
    }
  }, []);

  useEffect(() => {
    setActiveSection(initialSection);
  }, [initialSection]);

  useEffect(() => {
    void loadMsStatus();
    if (typeof window !== "undefined") {
      const params = new URLSearchParams(window.location.search);
      const sec = params.get("section");
      if (
        sec === "microsoft-account" ||
        sec === "notifications" ||
        sec === "general" ||
        sec === "data-refresh"
      ) {
        setActiveSection(sec);
      }
      const msState = params.get("ms_status");
      const msErr = params.get("ms_error");
      if (msState === "connected") {
        setBanner({
          tone: "success",
          text: "Microsoft 365 account connected and delegated email sending authorized.",
        });
      } else if (msState === "cancelled") {
        setBanner({
          tone: "info",
          text: "Microsoft sign-in was cancelled. Your existing FinOps session remains active.",
        });
      } else if (msState === "error") {
        setBanner({
          tone: "error",
          text: msErr
            ? `Microsoft sign-in could not be completed (${msErr}).`
            : "Microsoft sign-in could not be completed.",
        });
      }
    }
  }, [loadMsStatus]);

  const handleSignInMicrosoft = async () => {
    setActionBusy(true);
    setBanner(null);
    try {
      const pendingRaw =
        typeof window !== "undefined"
          ? window.sessionStorage.getItem("finops_pending_access_request")
          : null;
      const pendingCtx = pendingRaw ? (JSON.parse(pendingRaw) as Record<string, unknown>) : null;
      const returnTo = pendingCtx?.returnTo
        ? String(pendingCtx.returnTo)
        : "/?view=settings&section=microsoft-account";
      const res = await initiateMicrosoftLogin({
        return_to: returnTo,
        pending_request_context: pendingCtx,
      });
      if (!res.configured || !res.authorization_url) {
        setBanner({
          tone: "info",
          text:
            res.message ||
            "Microsoft SSO is not yet configured for this environment. Contact your administrator.",
        });
        return;
      }
      window.location.assign(res.authorization_url);
    } catch (err) {
      setBanner({
        tone: "error",
        text: err instanceof Error ? err.message : "Failed to start Microsoft sign-in.",
      });
    } finally {
      setActionBusy(false);
    }
  };

  const handleDisconnectMicrosoft = async () => {
    setActionBusy(true);
    setBanner(null);
    try {
      await disconnectMicrosoftAccount();
      await loadMsStatus();
      setBanner({
        tone: "info",
        text: "Microsoft 365 account disconnected.",
      });
    } catch (err) {
      setBanner({
        tone: "error",
        text: err instanceof Error ? err.message : "Failed to disconnect Microsoft account.",
      });
    } finally {
      setActionBusy(false);
    }
  };

  const hasPendingResource =
    typeof window !== "undefined" &&
    Boolean(window.sessionStorage.getItem("finops_pending_access_request"));

  return (
    <div className="max-w-4xl mx-auto space-y-5 pb-10">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-lg sm:text-xl font-bold text-navy-900 flex items-center gap-2">
            <Settings className="w-5 h-5 text-brand-600" />
            Settings
          </h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Manage platform governance, your optional Microsoft 365 account for sending access requests, and notifications.
          </p>
        </div>
        {hasPendingResource && onReturnToPendingResource && (
          <button
            type="button"
            onClick={onReturnToPendingResource}
            className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold bg-brand-600 text-white hover:bg-brand-700 transition min-h-[40px]"
          >
            Return to Resource
            <ExternalLink className="w-3.5 h-3.5" />
          </button>
        )}
      </div>

      {/* Section Tabs */}
      <div className="flex flex-wrap gap-1.5 p-1 bg-slate-100 rounded-xl border border-slate-200 w-full sm:w-fit">
        {(
          [
            { id: "general", label: "General", icon: <ShieldCheck className="w-3.5 h-3.5" /> },
            { id: "data-refresh", label: "Data Refresh & Sync", icon: <RefreshCw className="w-3.5 h-3.5" /> },
            { id: "microsoft-account", label: "Microsoft Account", icon: <Mail className="w-3.5 h-3.5" /> },
            { id: "notifications", label: "Notifications", icon: <Bell className="w-3.5 h-3.5" /> },
          ] as const
        ).map((tab) => {
          const active = activeSection === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveSection(tab.id)}
              className={`flex-1 sm:flex-initial inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold transition min-h-[38px] ${
                active
                  ? "bg-white text-navy-900 shadow-2xs border border-slate-200"
                  : "text-slate-600 hover:text-navy-900"
              }`}
            >
              {tab.icon}
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {banner && (
        <div
          className={`p-3 rounded-xl border text-xs flex items-start gap-2 ${
            banner.tone === "success"
              ? "bg-emerald-50 border-emerald-200 text-emerald-900"
              : banner.tone === "error"
              ? "bg-rose-50 border-rose-200 text-rose-900"
              : "bg-blue-50 border-blue-200 text-blue-900"
          }`}
        >
          {banner.tone === "success" ? (
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
          ) : (
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          )}
          <span>{banner.text}</span>
        </div>
      )}

      {/* Section 1: General */}
      {activeSection === "general" && (
        <div className="space-y-4">
          <div className="p-4 rounded-xl bg-emerald-50/70 border border-emerald-200 space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-bold text-xs text-navy-900 flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                Zero-Execution Safety Policy
              </span>
              <span className="font-mono text-[10px] uppercase font-bold text-emerald-800 bg-emerald-200/60 px-2 py-0.5 rounded">
                Active &bull; Enforced
              </span>
            </div>
            <p className="text-navy-700 leading-relaxed text-xs">
              This platform is strictly advisory and read-only. It never modifies IAM roles, starts compute, or alters cloud subscriptions.
            </p>
          </div>

          <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-400">
              Active Cloud Integrations
            </h2>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
              <div className="p-3 rounded-lg border border-slate-200">
                <div className="font-semibold text-navy-900">Microsoft Azure</div>
                <div className="text-[11px] text-slate-500 mt-0.5">Reader &amp; Cost Management Reader</div>
              </div>
              <div className="p-3 rounded-lg border border-slate-200">
                <div className="font-semibold text-navy-900">Amazon Web Services</div>
                <div className="text-[11px] text-slate-500 mt-0.5">ReadOnlyAccess &amp; FinOps Audit</div>
              </div>
              <div className="p-3 rounded-lg border border-slate-200">
                <div className="font-semibold text-navy-900">Google Cloud Platform</div>
                <div className="text-[11px] text-slate-500 mt-0.5">Viewer &amp; Monitoring Viewer</div>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
            <div className="p-3.5 rounded-xl bg-white border border-slate-200 space-y-1">
              <div className="text-slate-500 flex items-center gap-1.5 font-medium">
                <Calculator className="w-3.5 h-3.5 text-brand-500" />
                Pricing Engine Status
              </div>
              <div className="font-semibold text-navy-900">
                {backendStatus === "online" ? "Online & Deterministic" : "Offline / Fallback Cache"}
              </div>
            </div>
            <div className="p-3.5 rounded-xl bg-white border border-slate-200 space-y-1">
              <div className="text-slate-500 flex items-center gap-1.5 font-medium">
                <Cpu className="w-3.5 h-3.5 text-brand-500" />
                Target Region
              </div>
              <div className="font-semibold text-navy-900 font-mono">{targetRegion}</div>
            </div>
          </div>
        </div>
      )}

      {/* Section 2: Microsoft Account */}
      {activeSection === "microsoft-account" && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-2xs p-5 space-y-4">
          {loadingMs ? (
            <div className="flex items-center gap-2 text-xs text-slate-500 py-4">
              <Loader2 className="w-4 h-4 animate-spin text-brand-600" />
              <span>Checking Microsoft 365 account connection...</span>
            </div>
          ) : msStatus && (msStatus.connected || msStatus.connection_status === "reconnect_required") ? (
            <div className="space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-xl bg-slate-50 border border-slate-200 flex items-center justify-center shrink-0">
                    <MicrosoftLogo className="w-6 h-6" />
                  </div>
                  <div>
                    <div className="text-sm font-bold text-navy-900">{msStatus.display_name}</div>
                    <div className="text-xs text-slate-600">{msStatus.email}</div>
                  </div>
                </div>
                <span
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-semibold w-fit ${
                    msStatus.connection_status === "connected"
                      ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                      : "bg-amber-50 text-amber-800 border border-amber-200"
                  }`}
                >
                  <span
                    className={`w-2 h-2 rounded-full ${
                      msStatus.connection_status === "connected" ? "bg-emerald-500" : "bg-amber-500"
                    }`}
                  />
                  {msStatus.connection_status === "connected" ? "Connected" : "Reconnect Required"}
                </span>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs bg-slate-50 rounded-lg p-3.5 border border-slate-200">
                <div>
                  <span className="text-slate-500 block text-[11px]">Organization</span>
                  <span className="font-semibold text-navy-900">
                    {msStatus.organization || "Organizational Directory"}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500 block text-[11px]">Email Sending Authorization</span>
                  <span className="font-semibold text-navy-900">
                    {msStatus.mail_send_authorized ? "Authorized (Delegated Mail.Send)" : "Not Authorized"}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500 block text-[11px]">Last Connected</span>
                  <span className="font-semibold text-navy-900">
                    {msStatus.last_connected_at
                      ? new Date(msStatus.last_connected_at).toLocaleString()
                      : "Just now"}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500 block text-[11px]">Usage</span>
                  <span className="font-medium text-slate-700">
                    Used only for access requests initiated by you
                  </span>
                </div>
              </div>

              {msStatus.status_message && (
                <div className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-lg p-2.5">
                  {msStatus.status_message}
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2.5">
                {msStatus.connection_status === "reconnect_required" && (
                  <button
                    type="button"
                    disabled={actionBusy}
                    onClick={handleSignInMicrosoft}
                    className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold bg-brand-600 text-white hover:bg-brand-700 disabled:opacity-60 transition min-h-[40px]"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    Reconnect Microsoft Account
                  </button>
                )}
                <button
                  type="button"
                  disabled={actionBusy}
                  onClick={handleDisconnectMicrosoft}
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold border border-slate-300 text-slate-700 hover:bg-slate-50 disabled:opacity-60 transition min-h-[40px]"
                >
                  <LogOut className="w-3.5 h-3.5" />
                  Disconnect
                </button>
              </div>
            </div>
          ) : (
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
              <div className="flex items-start gap-3.5">
                <div className="w-11 h-11 rounded-xl bg-slate-50 border border-slate-200 flex items-center justify-center shrink-0">
                  <MicrosoftLogo className="w-6 h-6" />
                </div>
                <div className="space-y-1">
                  <h2 className="text-sm font-bold text-navy-900">Microsoft 365 Account</h2>
                  <p className="text-xs text-slate-600 max-w-xl leading-relaxed">
                    Connect your corporate Microsoft 365 account to send read-only access requests directly from your mailbox to resource owners and approvers. Optional for cloud monitoring.
                  </p>
                  {msStatus && !msStatus.sso_configured && (
                    <p className="text-[11px] text-amber-700 font-medium">
                      Organizational Microsoft Entra SSO registration is pending configuration on this server.
                    </p>
                  )}
                </div>
              </div>
              <button
                type="button"
                disabled={actionBusy}
                onClick={handleSignInMicrosoft}
                className="inline-flex items-center justify-center gap-2.5 px-4 py-2.5 rounded-lg text-xs font-semibold bg-white border border-slate-300 text-navy-900 hover:bg-slate-50 shadow-2xs disabled:opacity-60 transition shrink-0 min-h-[44px]"
              >
                {actionBusy ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <MicrosoftLogo className="w-4 h-4" />
                )}
                <span>Sign in with Microsoft</span>
              </button>
            </div>
          )}
        </div>
      )}

      {/* Section 3: Notifications */}
      {activeSection === "notifications" && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 space-y-3">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div>
              <h2 className="text-sm font-bold text-navy-900">Push &amp; Alert Notifications</h2>
              <p className="text-xs text-slate-600 mt-0.5">
                Manage browser push subscriptions, device registrations, and FinOps alert preferences.
              </p>
            </div>
            {onOpenPushNotifications && (
              <button
                type="button"
                onClick={onOpenPushNotifications}
                className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg text-xs font-semibold bg-slate-900 text-white hover:bg-slate-800 transition min-h-[40px]"
              >
                <Bell className="w-3.5 h-3.5" />
                Open Notification Preferences
              </button>
            )}
          </div>
        </div>
      )}
      {/* Section 4: Data Refresh & Synchronization */}
      {activeSection === "data-refresh" && (
        <div className="space-y-6">
          <RefreshSettingsPanel />
          <RefreshHistoryTable />
        </div>
      )}
    </div>
  );
};

