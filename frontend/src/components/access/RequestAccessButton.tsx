"use client";

import React, { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  KeyRound,
  Loader2,
  Mail,
  ShieldAlert,
  UserCheck,
} from "lucide-react";
import {
  getMicrosoftAccountStatus,
  oneClickAccessRequest,
  oneClickBatchAccessRequest,
} from "@/lib/api";
import type {
  AccessRequestDetail,
  PermissionAvailabilityStatus,
} from "@/types/accessRequests";

export interface RequestAccessButtonProps {
  connectionId: string;
  provider: string;
  workloadId: string;
  workloadName: string;
  capability: string;
  requiredPermission: string;
  availabilityStatus: PermissionAvailabilityStatus;
  approverName?: string | null;
  approverEmail?: string | null;
  activeRequestId?: string | null;
  activeRequestStatus?: string | null;
  onSuccess?: (detail: AccessRequestDetail) => void;
  onViewRequest?: (requestId: string) => void;
  onNavigateToSettings?: () => void;
  onResolveOwner?: () => void;
}

export const RequestAccessButton: React.FC<RequestAccessButtonProps> = ({
  connectionId,
  provider,
  workloadId,
  workloadName,
  capability,
  requiredPermission,
  availabilityStatus,
  approverName,
  approverEmail,
  activeRequestId,
  activeRequestStatus,
  onSuccess,
  onViewRequest,
  onNavigateToSettings,
  onResolveOwner,
}) => {
  const [submitting, setSubmitting] = useState(false);
  const [createdDetail, setCreatedDetail] = useState<AccessRequestDetail | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [needsMicrosoftConnect, setNeedsMicrosoftConnect] = useState(false);

  // Diagnostic-only statuses: never blindly raise permission requests
  if (
    availabilityStatus === "SOURCE_NOT_FOUND" ||
    availabilityStatus === "SOURCE_TYPE_UNSUPPORTED" ||
    availabilityStatus === "API_DISABLED" ||
    availabilityStatus === "DATA_UNAVAILABLE" ||
    availabilityStatus === "PROVIDER_ERROR"
  ) {
    return (
      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-[11px] font-medium bg-slate-100 text-slate-600 border border-slate-200">
        <ShieldAlert className="w-3 h-3 text-slate-500" />
        {availabilityStatus === "SOURCE_NOT_FOUND"
          ? "Source Not Found"
          : availabilityStatus === "SOURCE_TYPE_UNSUPPORTED"
          ? "Unsupported Type"
          : availabilityStatus === "API_DISABLED"
          ? "API Disabled"
          : "Unavailable"}
      </span>
    );
  }

  if (availabilityStatus === "ACCESS_GRANTED") {
    return (
      <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700">
        <CheckCircle2 className="w-3.5 h-3.5" />
        Available
      </span>
    );
  }

  if (availabilityStatus === "OWNER_UNKNOWN" || !approverEmail) {
    return (
      <button
        type="button"
        onClick={onResolveOwner}
        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-amber-50 text-amber-800 border border-amber-200 hover:bg-amber-100 transition min-h-[36px]"
      >
        <UserCheck className="w-3.5 h-3.5" />
        Resolve Owner
      </button>
    );
  }

  const effectiveRequestId = createdDetail?.id || activeRequestId;
  if (effectiveRequestId) {
    return (
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200">
            <CheckCircle2 className="w-3.5 h-3.5" />
            Request Raised ({createdDetail?.status || activeRequestStatus || "AWAITING_APPROVAL"})
          </span>
          {onViewRequest && (
            <button
              type="button"
              onClick={() => onViewRequest(effectiveRequestId)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold text-brand-700 hover:bg-brand-50 border border-brand-200 transition"
            >
              View Request
              <ExternalLink className="w-3 h-3" />
            </button>
          )}
        </div>
        {createdDetail && (
          <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200 text-[11px] text-slate-700 space-y-0.5">
            <div>
              <strong>Request ID:</strong> {createdDetail.request_code} &bull;{" "}
              <strong>Status:</strong> {createdDetail.email_delivery_status}
            </div>
            <div>
              <strong>From:</strong> {createdDetail.sender_email || createdDetail.requester_email} &rarr;{" "}
              <strong>To:</strong> {createdDetail.approver_email}
            </div>
            <div>
              <strong>Requested:</strong> {new Date(createdDetail.created_at).toLocaleString()}
            </div>
          </div>
        )}
      </div>
    );
  }

  const handleClick = async () => {
    setSubmitting(true);
    setErrorMsg(null);
    setNeedsMicrosoftConnect(false);
    try {
      const ms = await getMicrosoftAccountStatus().catch(() => null);
      if (ms && ms.sso_configured && (!ms.connected || ms.connection_status === "reconnect_required")) {
        if (typeof window !== "undefined") {
          window.sessionStorage.setItem(
            "finops_pending_access_request",
            JSON.stringify({
              connectionId,
              provider,
              workloadId,
              workloadName,
              capability,
              returnTo: window.location.pathname + window.location.search,
            })
          );
        }
        setNeedsMicrosoftConnect(true);
        return;
      }

      const detail = await oneClickAccessRequest({
        connection_id: connectionId,
        provider,
        workload_id: workloadId,
        capability,
        use_microsoft_delegated: Boolean(ms?.sso_configured && ms?.connected),
      });
      setCreatedDetail(detail);
      onSuccess?.(detail);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to submit access request.";
      if (msg.includes("MICROSOFT_NOT_CONNECTED") || msg.includes("RECONNECT_REQUIRED")) {
        setNeedsMicrosoftConnect(true);
      } else {
        setErrorMsg(msg);
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-1.5">
      <div className="flex flex-col sm:flex-row sm:items-center gap-2">
        <button
          type="button"
          disabled={submitting}
          onClick={handleClick}
          className="inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-brand-600 text-white hover:bg-brand-700 disabled:opacity-60 transition min-h-[36px]"
        >
          {submitting ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <KeyRound className="w-3.5 h-3.5" />
          )}
          <span>{submitting ? "Sending Request..." : "Request Access"}</span>
        </button>
        <span className="text-[11px] text-slate-600">
          To: <strong className="text-navy-900">{approverName || approverEmail}</strong> ({approverEmail}) &bull;{" "}
          <span className="font-mono">{requiredPermission}</span>
        </span>
      </div>

      {needsMicrosoftConnect && (
        <div className="p-2.5 rounded-lg bg-blue-50 border border-blue-200 text-xs text-blue-900 flex flex-wrap items-center justify-between gap-2">
          <span className="flex items-center gap-1.5">
            <Mail className="w-3.5 h-3.5 text-blue-600 shrink-0" />
            Microsoft 365 account authorization is required to send this access request from your mailbox.
          </span>
          {onNavigateToSettings && (
            <button
              type="button"
              onClick={onNavigateToSettings}
              className="px-2.5 py-1 rounded bg-blue-700 text-white font-semibold text-[11px] hover:bg-blue-800 transition"
            >
              Connect Microsoft Account
            </button>
          )}
        </div>
      )}

      {errorMsg && (
        <div className="p-2 rounded-lg bg-rose-50 border border-rose-200 text-[11px] text-rose-800 flex items-center gap-1.5">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}
    </div>
  );
};

export const RequestAllMissingPermissionsButton: React.FC<{
  connectionId: string;
  provider: string;
  workloadId: string;
  workloadName: string;
  capabilities: string[];
  approverEmail?: string | null;
  onSuccess?: (details: AccessRequestDetail[]) => void;
}> = ({
  connectionId,
  provider,
  workloadId,
  capabilities,
  approverEmail,
  onSuccess,
}) => {
  const [busy, setBusy] = useState(false);
  const [doneCount, setDoneCount] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);

  if (capabilities.length === 0 || !approverEmail) return null;

  const handleBatch = async () => {
    setBusy(true);
    setErr(null);
    try {
      const ms = await getMicrosoftAccountStatus().catch(() => null);
      const res = await oneClickBatchAccessRequest({
        connection_id: connectionId,
        provider,
        workload_id: workloadId,
        capabilities,
        use_microsoft_delegated: Boolean(ms?.sso_configured && ms?.connected),
      });
      setDoneCount(res.grouped_count);
      onSuccess?.(res.requests);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Batch request failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-1">
      <button
        type="button"
        disabled={busy || doneCount !== null}
        onClick={handleBatch}
        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-900 text-white hover:bg-slate-800 disabled:opacity-60 transition min-h-[36px]"
      >
        {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <KeyRound className="w-3.5 h-3.5" />}
        <span>
          {doneCount !== null
            ? `Raised (${doneCount} grouped request)`
            : `Request All Missing Permissions (${capabilities.length})`}
        </span>
      </button>
      {err && <div className="text-[11px] text-rose-700">{err}</div>}
    </div>
  );
};

