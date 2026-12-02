"use client";

import React, { useState, useEffect } from "react";
import {
  X,
  ShieldCheck,
  Mail,
  AlertTriangle,
  Loader2,
  KeyRound,
} from "lucide-react";
import {
  AccessRequestDetail,
  OwnerResolutionResult,
  PermissionFindingItem,
} from "@/types/accessRequests";
import { createAccessRequest } from "@/lib/api";

interface AccessRequestModalProps {
  isOpen: boolean;
  onClose: () => void;
  connectionId: string;
  provider: string;
  workspaceId?: string | null;
  workspaceName?: string | null;
  workloadId: string;
  workloadName: string;
  workloadType?: string;
  ownerResolution: OwnerResolutionResult | null;
  eligibleFindings: PermissionFindingItem[];
  onSubmitted?: (created: AccessRequestDetail) => void;
}

export const AccessRequestModal: React.FC<AccessRequestModalProps> = ({
  isOpen,
  onClose,
  connectionId,
  provider,
  workspaceId,
  workspaceName,
  workloadId,
  workloadName,
  workloadType = "databricks_job",
  ownerResolution,
  eligibleFindings,
  onSubmitted,
}) => {
  const [selectedCaps, setSelectedCaps] = useState<string[]>([]);
  const [justification, setJustification] = useState<string>(
    "Read-only access requested to analyze workload performance, source code, and cost optimization opportunities."
  );
  const [durationDays, setDurationDays] = useState<number>(30);
  const [routeToAdmin, setRouteToAdmin] = useState<boolean>(false);
  const [confirmSendEmail, setConfirmSendEmail] = useState<boolean>(false);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    setSelectedCaps(
      eligibleFindings
        .filter((f) => f.request_eligible && !f.active_request_id)
        .map((f) => f.capability)
    );
    setRouteToAdmin(Boolean(ownerResolution?.requires_admin_routing));
    setConfirmSendEmail(false);
    setErrorMsg(null);
  }, [isOpen, eligibleFindings, ownerResolution]);

  useEffect(() => {
    if (!isOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const selectedItems = eligibleFindings.filter((f) => selectedCaps.includes(f.capability));
  const identityRequiringAccess =
    selectedItems[0]?.identity_requiring_access || `Connection:${workspaceName || connectionId}`;
  const approverEmail = routeToAdmin
    ? ownerResolution?.cloud_admin_email || ownerResolution?.access_approver_email || ""
    : ownerResolution?.access_approver_email || "";
  const approverName = routeToAdmin
    ? ownerResolution?.cloud_admin_name || "Platform Access Administrator"
    : ownerResolution?.access_approver_name || approverEmail || "Unresolved";

  const handleToggleCap = (cap: string) => {
    setSelectedCaps((prev) =>
      prev.includes(cap) ? prev.filter((c) => c !== cap) : [...prev, cap]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (selectedItems.length === 0) {
      setErrorMsg("Select at least one missing permission to request.");
      return;
    }
    if (justification.trim().length < 10) {
      setErrorMsg("Please provide a clear business justification (at least 10 characters).");
      return;
    }
    if (!confirmSendEmail) {
      setErrorMsg("Please confirm sending the read-only access request notification.");
      return;
    }

    setSubmitting(true);
    setErrorMsg(null);
    try {
      const created = await createAccessRequest({
        connection_id: connectionId,
        provider,
        workspace_id: workspaceId || null,
        workspace_name: workspaceName || null,
        workload_id: workloadId,
        workload_name: workloadName,
        workload_type: workloadType,
        identity_requiring_access: identityRequiringAccess,
        approver_name: approverName,
        approver_email: approverEmail || null,
        route_to_admin: routeToAdmin,
        business_justification: justification.trim(),
        requested_duration_days: durationDays,
        items: selectedItems.map((f) => ({
          capability: f.capability,
          requested_permission: f.required_permission,
          provider_permission_id: f.provider_permission_id || null,
          resource_scope: f.resource_scope,
          is_mandatory: f.is_mandatory,
          grant_instructions: f.grant_instructions,
        })),
        confirm_send_email: true,
        idempotency_key: `ar-${connectionId}-${workloadId}-${Date.now()}`,
      });
      onSubmitted?.(created);
      onClose();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to submit access request.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[65] flex items-end sm:items-center justify-center bg-slate-900/55 backdrop-blur-xs p-0 sm:p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="access-request-modal-title"
    >
      <div className="w-full max-w-2xl bg-white rounded-t-2xl sm:rounded-2xl border border-slate-200 shadow-2xl overflow-hidden flex flex-col max-h-[92dvh] pb-safe">
        <div className="px-4 sm:px-6 py-3.5 border-b border-slate-200 flex items-center justify-between gap-2 bg-slate-50">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-9 h-9 rounded-lg bg-slate-900 text-white flex items-center justify-center shrink-0">
              <KeyRound className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <h3
                id="access-request-modal-title"
                className="text-sm sm:text-base font-bold text-slate-900 truncate"
              >
                Request Read-Only Optimization Access
              </h3>
              <p className="text-[11px] text-slate-500 truncate">
                {workloadName} ({workloadId}) &bull; {provider}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close access request dialog"
            className="min-w-[44px] min-h-[44px] flex items-center justify-center rounded-lg text-slate-500 hover:bg-slate-200/60 shrink-0"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-4 sm:p-6 overflow-y-auto space-y-4 text-xs">
          <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 flex items-start gap-2">
            <ShieldCheck className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
            <div>
              <strong>Strictly Read-Only Advisory Classification:</strong> This request asks only for
              read-only inspection permissions. It does not authorize job execution, compute start, or
              infrastructure changes.
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3 rounded-xl bg-slate-50 border border-slate-200">
            <div>
              <span className="text-[10px] uppercase font-semibold text-slate-400 block">
                Workspace / Scope
              </span>
              <span className="font-semibold text-slate-800 break-all">
                {workspaceName || workspaceId || connectionId}
              </span>
            </div>
            <div>
              <span className="text-[10px] uppercase font-semibold text-slate-400 block">
                Identity Requiring Access
              </span>
              <span className="font-mono text-slate-800 break-all">{identityRequiringAccess}</span>
            </div>
            <div>
              <span className="text-[10px] uppercase font-semibold text-slate-400 block">
                Verified Approver
              </span>
              <span className="font-semibold text-slate-800 break-all">
                {approverEmail ? `${approverName} (${approverEmail})` : "Owner Resolution Required"}
              </span>
            </div>
            <div>
              <span className="text-[10px] uppercase font-semibold text-slate-400 block">
                Resolution Confidence
              </span>
              <span className="font-medium text-slate-700 capitalize">
                {ownerResolution?.confidence || "unresolved"} ({ownerResolution?.resolution_source || "none"})
              </span>
            </div>
          </div>

          {ownerResolution?.requires_admin_routing && (
            <label className="flex items-start gap-2.5 p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 cursor-pointer">
              <input
                type="checkbox"
                checked={routeToAdmin}
                onChange={(e) => setRouteToAdmin(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                <strong>Job owner could not be resolved.</strong> Route this request to the configured
                Platform Access Administrator ({ownerResolution.cloud_admin_email || "configure fallback admin"}).
              </span>
            </label>
          )}

          <div className="space-y-2">
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
              Select Missing Permissions
            </div>
            <div className="space-y-2">
              {eligibleFindings.map((f) => {
                const alreadyActive = Boolean(f.active_request_id);
                return (
                  <label
                    key={f.capability}
                    className={`flex items-start gap-2.5 p-3 rounded-xl border transition ${
                      alreadyActive
                        ? "bg-slate-50 border-slate-200 opacity-60 cursor-not-allowed"
                        : selectedCaps.includes(f.capability)
                          ? "bg-blue-50/50 border-blue-300 cursor-pointer"
                          : "bg-white border-slate-200 cursor-pointer hover:bg-slate-50"
                    }`}
                  >
                    <input
                      type="checkbox"
                      disabled={alreadyActive}
                      checked={selectedCaps.includes(f.capability)}
                      onChange={() => handleToggleCap(f.capability)}
                      className="mt-0.5"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center justify-between gap-1">
                        <span className="font-semibold text-slate-900">{f.required_permission}</span>
                        {alreadyActive && (
                          <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px] font-semibold">
                            Active request ({f.active_request_status})
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] font-mono text-slate-500 break-all mt-0.5">
                        Scope: {f.resource_scope}
                      </div>
                    </div>
                  </label>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="sm:col-span-2 space-y-1">
              <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-500">
                Business Justification
              </label>
              <textarea
                rows={3}
                value={justification}
                onChange={(e) => setJustification(e.target.value)}
                className="w-full rounded-xl border border-slate-300 p-2.5 text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-slate-900"
                required
              />
            </div>
            <div className="space-y-1">
              <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-500">
                Access Duration (Days)
              </label>
              <select
                value={durationDays}
                onChange={(e) => setDurationDays(Number(e.target.value))}
                className="w-full min-h-[44px] rounded-xl border border-slate-300 px-3 text-xs text-slate-900 bg-white"
              >
                <option value={7}>7 days</option>
                <option value={30}>30 days (Recommended)</option>
                <option value={90}>90 days</option>
                <option value={180}>180 days</option>
              </select>
            </div>
          </div>

          <label className="flex items-start gap-2.5 p-3 rounded-xl border border-slate-200 bg-slate-50 cursor-pointer">
            <input
              type="checkbox"
              checked={confirmSendEmail}
              onChange={(e) => setConfirmSendEmail(e.target.checked)}
              className="mt-0.5"
            />
            <span className="text-slate-700">
              I confirm creating this read-only access request and queueing an approval notification email
              to <strong>{approverEmail || "the assigned approver"}</strong>.
            </span>
          </label>

          {errorMsg && (
            <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          <div className="flex flex-col-reverse sm:flex-row items-stretch sm:items-center justify-end gap-2 pt-2 border-t border-slate-200">
            <button
              type="button"
              onClick={onClose}
              className="min-h-[44px] px-4 py-2 rounded-xl border border-slate-300 text-slate-700 font-semibold hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting || selectedItems.length === 0 || !approverEmail}
              className="min-h-[44px] px-4 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white font-semibold flex items-center justify-center gap-2 disabled:opacity-50"
            >
              {submitting ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>Submitting...</span>
                </>
              ) : (
                <>
                  <Mail className="w-4 h-4" />
                  <span>Submit &amp; Notify Owner</span>
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
