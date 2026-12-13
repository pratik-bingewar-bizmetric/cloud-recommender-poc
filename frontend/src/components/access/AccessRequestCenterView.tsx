"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  Search,
  RefreshCw,
  CheckCircle2,
  XCircle,
  Bell,
  Download,
  X,
  AlertTriangle,
  KeyRound,
  HelpCircle,
} from "lucide-react";
import { AccessRequestDetail, AccessRequestSummary } from "@/types/accessRequests";
import {
  approveAccessRequest,
  cancelAccessRequest,
  getAccessRequestDetail,
  listAccessRequests,
  rejectAccessRequest,
  remindAccessRequest,
  requestMoreAccessInfo,
  retryAccessRequestEmail,
  revalidateAccessRequest,
} from "@/lib/api";

interface AccessRequestCenterViewProps {
  initialSelectedRequestId?: string | null;
}

const STATUS_BADGES: Record<string, string> = {
  DRAFT: "bg-slate-100 text-slate-700",
  REQUEST_RAISED: "bg-blue-50 text-blue-700",
  AWAITING_APPROVAL: "bg-amber-50 text-amber-800 border border-amber-200",
  APPROVED_PENDING_GRANT: "bg-indigo-50 text-indigo-800 border border-indigo-200",
  ACCESS_VERIFICATION_PENDING: "bg-indigo-50 text-indigo-800 border border-indigo-200",
  ACCESS_GRANTED_VERIFIED: "bg-emerald-50 text-emerald-700 border border-emerald-200",
  ACCESS_PARTIALLY_GRANTED: "bg-teal-50 text-teal-800 border border-teal-200",
  REJECTED: "bg-rose-50 text-rose-700 border border-rose-200",
  CANCELLED: "bg-slate-100 text-slate-500",
  ACCESS_EXPIRED: "bg-slate-100 text-slate-600",
};

function formatLocalTimestamp(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "Local";
  return `${d.toLocaleString()} (${tz})`;
}

export const AccessRequestCenterView: React.FC<AccessRequestCenterViewProps> = ({
  initialSelectedRequestId = null,
}) => {
  const [requests, setRequests] = useState<AccessRequestSummary[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [providerFilter, setProviderFilter] = useState<string>("");
  const [search, setSearch] = useState<string>("");

  const [selectedDetail, setSelectedDetail] = useState<AccessRequestDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);
  const [actionBusy, setActionBusy] = useState<boolean>(false);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [reviewComment, setReviewComment] = useState<string>("");

  const loadRequests = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await listAccessRequests({
        status: statusFilter || undefined,
        provider: providerFilter || undefined,
        search: search.trim() || undefined,
      });
      setRequests(res.requests);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load access requests.");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, providerFilter, search]);

  useEffect(() => {
    loadRequests();
  }, [loadRequests]);

  const openDetail = useCallback(async (id: string) => {
    setDetailLoading(true);
    setActionMessage(null);
    try {
      const d = await getAccessRequestDetail(id);
      setSelectedDetail(d);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load request detail.");
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    if (initialSelectedRequestId) {
      openDetail(initialSelectedRequestId);
    }
  }, [initialSelectedRequestId, openDetail]);

  const handleExportCsv = () => {
    const headers = [
      "Request Code",
      "Provider",
      "Workload",
      "Requested Permissions",
      "Requester",
      "Approver",
      "Status",
      "Email Delivery",
      "Created At",
    ];
    const rows = requests.map((r) => [
      r.request_code,
      r.provider,
      r.workload_name,
      r.requested_permissions_summary,
      r.requester_email,
      r.approver_email || "",
      r.status,
      r.email_delivery_status,
      r.created_at,
    ]);
    const csv = [headers, ...rows]
      .map((line) => line.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(","))
      .join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "finops-access-requests.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  const runAction = async (fn: () => Promise<void>) => {
    setActionBusy(true);
    setActionMessage(null);
    try {
      await fn();
      await loadRequests();
    } catch (err) {
      setActionMessage(err instanceof Error ? err.message : "Action failed.");
    } finally {
      setActionBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="bg-white border border-slate-200 rounded-2xl p-4 sm:p-5 shadow-xs space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <KeyRound className="w-5 h-5 text-slate-900" />
              <h2 className="text-base sm:text-lg font-bold text-slate-900">
                Enterprise Access Request Center
              </h2>
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              Track read-only optimization access requests, owner approvals, email delivery, and live permission revalidation.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleExportCsv}
              className="min-h-[44px] sm:min-h-[36px] px-3 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 inline-flex items-center gap-1.5"
            >
              <Download className="w-3.5 h-3.5" />
              <span>Export CSV</span>
            </button>
            <button
              type="button"
              onClick={loadRequests}
              className="min-h-[44px] sm:min-h-[36px] px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold inline-flex items-center gap-1.5"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        {/* Filters */}
        <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5 text-xs">
          <div className="sm:col-span-2 relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="Search request ID, workload, or approver..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full min-h-[44px] sm:min-h-[38px] pl-8 pr-3 rounded-lg border border-slate-200 text-xs"
            />
          </div>
          <select
            value={providerFilter}
            onChange={(e) => setProviderFilter(e.target.value)}
            className="min-h-[44px] sm:min-h-[38px] px-3 rounded-lg border border-slate-200 text-xs bg-white"
          >
            <option value="">All Providers</option>
            <option value="aws_databricks">AWS Databricks</option>
            <option value="azure_databricks">Azure Databricks</option>
            <option value="azure">Microsoft Azure</option>
            <option value="aws">AWS</option>
            <option value="gcp">Google Cloud</option>
          </select>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="min-h-[44px] sm:min-h-[38px] px-3 rounded-lg border border-slate-200 text-xs bg-white"
          >
            <option value="">All Statuses</option>
            <option value="AWAITING_APPROVAL">Awaiting Approval</option>
            <option value="APPROVED_PENDING_GRANT">Approved — Pending Grant</option>
            <option value="ACCESS_VERIFICATION_PENDING">Verification Pending</option>
            <option value="ACCESS_GRANTED_VERIFIED">Granted &amp; Verified</option>
            <option value="REJECTED">Rejected</option>
            <option value="CANCELLED">Cancelled</option>
          </select>
        </div>

        {errorMsg && (
          <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {/* Mobile Cards (< md) */}
        <div className="md:hidden space-y-2.5">
          {requests.length === 0 && !loading ? (
            <div className="p-6 text-center text-xs text-slate-500 border border-dashed border-slate-200 rounded-xl">
              No access requests found. Raise a request from any restricted workload capability.
            </div>
          ) : (
            requests.map((r) => (
              <div
                key={`mobile-${r.id}`}
                onClick={() => openDetail(r.id)}
                className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-2 cursor-pointer hover:bg-slate-50"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-mono text-[11px] font-bold text-slate-700">
                      {r.request_code}
                    </div>
                    <div className="font-semibold text-sm text-slate-900 break-words">
                      {r.workload_name}
                    </div>
                  </div>
                  <span
                    className={`shrink-0 px-2 py-0.5 rounded text-[10px] font-semibold ${
                      STATUS_BADGES[r.status] || "bg-slate-100 text-slate-700"
                    }`}
                  >
                    {r.status}
                  </span>
                </div>
                <div className="text-[11px] text-slate-600">{r.requested_permissions_summary}</div>
                <div className="text-[11px] text-slate-500">
                  Approver: {r.approver_email || "Unassigned"} &bull; Email: {r.email_delivery_status}
                </div>
                <button
                  type="button"
                  className="w-full min-h-[44px] rounded-lg border border-slate-200 bg-slate-50 text-xs font-semibold text-slate-800"
                >
                  Review &amp; Timeline
                </button>
              </div>
            ))
          )}
        </div>

        {/* Desktop Table (>= md) */}
        <div className="hidden md:block overflow-x-auto border border-slate-200 rounded-xl">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold text-slate-500">
              <tr>
                <th className="py-2.5 px-3.5">Request ID</th>
                <th className="py-2.5 px-3">Provider &amp; Workload</th>
                <th className="py-2.5 px-3">Requested Permission</th>
                <th className="py-2.5 px-3">Approver</th>
                <th className="py-2.5 px-3">Email</th>
                <th className="py-2.5 px-3">Status</th>
                <th className="py-2.5 px-3.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {requests.length === 0 && !loading ? (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-slate-400">
                    No access requests recorded yet.
                  </td>
                </tr>
              ) : (
                requests.map((r) => (
                  <tr
                    key={r.id}
                    onClick={() => openDetail(r.id)}
                    className="hover:bg-slate-50 cursor-pointer"
                  >
                    <td className="py-3 px-3.5 font-mono font-semibold text-slate-800">
                      {r.request_code}
                    </td>
                    <td className="py-3 px-3">
                      <div className="font-semibold text-slate-900">{r.workload_name}</div>
                      <div className="text-[11px] text-slate-500">{r.provider}</div>
                    </td>
                    <td className="py-3 px-3 text-slate-700 max-w-xs truncate">
                      {r.requested_permissions_summary}
                    </td>
                    <td className="py-3 px-3 text-slate-700">{r.approver_email || "—"}</td>
                    <td className="py-3 px-3">
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] font-medium ${
                          r.email_delivery_status === "MOCK_SIMULATED"
                            ? "bg-amber-50 text-amber-800 border border-amber-200"
                            : "bg-slate-100 text-slate-700"
                        }`}
                      >
                        {r.email_delivery_status === "MOCK_SIMULATED"
                          ? "Simulated (Mock)"
                          : r.email_delivery_status}
                      </span>
                    </td>
                    <td className="py-3 px-3">
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] font-semibold ${
                          STATUS_BADGES[r.status] || "bg-slate-100 text-slate-700"
                        }`}
                      >
                        {r.status}
                      </span>
                    </td>
                    <td className="py-3 px-3.5 text-right">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          openDetail(r.id);
                        }}
                        className="px-2.5 py-1 rounded-md border border-slate-200 bg-white hover:bg-slate-100 text-slate-800 text-xs font-semibold"
                      >
                        Review
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Request Detail & Owner Approval Portal Modal */}
      {(selectedDetail || detailLoading) && (
        <div
          className="fixed inset-0 z-[65] flex items-end sm:items-center justify-center bg-slate-900/55 backdrop-blur-xs p-0 sm:p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="w-full max-w-3xl bg-white rounded-t-2xl sm:rounded-2xl border border-slate-200 shadow-2xl overflow-hidden flex flex-col max-h-[92dvh] pb-safe">
            <div className="px-4 sm:px-6 py-3.5 border-b border-slate-200 flex items-center justify-between gap-2 bg-slate-50">
              <div>
                <div className="font-mono text-xs font-bold text-slate-500">
                  {selectedDetail?.request_code || "Loading..."}
                </div>
                <h3 className="text-sm sm:text-base font-bold text-slate-900">
                  {selectedDetail?.workload_name || "Access Request Review"}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setSelectedDetail(null)}
                aria-label="Close request detail"
                className="min-w-[44px] min-h-[44px] flex items-center justify-center rounded-lg text-slate-500 hover:bg-slate-200/60"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {selectedDetail && (
              <div className="p-4 sm:p-6 overflow-y-auto space-y-4 text-xs">
                {selectedDetail.status === "APPROVED_PENDING_GRANT" && (
                  <div className="p-3 rounded-xl bg-indigo-50 border border-indigo-200 text-indigo-900 flex items-center justify-between gap-2 flex-wrap">
                    <span>
                      <strong>Approved — awaiting permission verification.</strong> Grant the read-only
                      permission in the cloud portal, then click Recheck Access.
                    </span>
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() =>
                        runAction(async () => {
                          const res = await revalidateAccessRequest(selectedDetail.id);
                          setSelectedDetail(res.request);
                          setActionMessage(res.message);
                        })
                      }
                      className="min-h-[40px] px-3 py-1.5 rounded-lg bg-indigo-700 hover:bg-indigo-800 text-white font-semibold"
                    >
                      Recheck Access
                    </button>
                  </div>
                )}

                {actionMessage && (
                  <div className="p-3 rounded-xl bg-slate-100 border border-slate-200 text-slate-800 font-medium">
                    {actionMessage}
                  </div>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3 rounded-xl bg-slate-50 border border-slate-200">
                  <div>
                    <span className="text-[10px] uppercase text-slate-400 font-semibold block">
                      Requester
                    </span>
                    <span className="font-semibold text-slate-800">
                      {selectedDetail.requester_name} ({selectedDetail.requester_email})
                    </span>
                    {selectedDetail.sender_email && (
                      <span className="text-[11px] text-slate-600 block mt-0.5">
                        Sender: <strong>{selectedDetail.sender_email}</strong>
                      </span>
                    )}
                  </div>
                  <div>
                    <span className="text-[10px] uppercase text-slate-400 font-semibold block">
                      Assigned Approver
                    </span>
                    <span className="font-semibold text-slate-800">
                      {selectedDetail.approver_name} ({selectedDetail.approver_email})
                    </span>
                  </div>
                  <div>
                    <span className="text-[10px] uppercase text-slate-400 font-semibold block">
                      Created At
                    </span>
                    <span className="text-slate-700">{formatLocalTimestamp(selectedDetail.created_at)}</span>
                  </div>
                  <div>
                    <span className="text-[10px] uppercase text-slate-400 font-semibold block">
                      Email Delivery Status
                    </span>
                    <span className="font-semibold text-slate-800">
                      {selectedDetail.email_delivery_status}
                    </span>
                  </div>
                </div>

                <div className="space-y-1">
                  <div className="text-[11px] font-bold uppercase text-slate-500">
                    Business Justification
                  </div>
                  <p className="p-3 rounded-xl bg-white border border-slate-200 text-slate-700">
                    {selectedDetail.business_justification}
                  </p>
                </div>

                {/* Requested Items + Grant Instructions */}
                <div className="space-y-2">
                  <div className="text-[11px] font-bold uppercase text-slate-500">
                    Requested Read-Only Permissions &amp; Least-Privilege Grant Guidance
                  </div>
                  {selectedDetail.items.map((item) => (
                    <div
                      key={item.id}
                      className="p-3 rounded-xl border border-slate-200 bg-white space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-slate-900">{item.requested_permission}</span>
                        <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[10px] font-semibold">
                          {item.verification_status}
                        </span>
                      </div>
                      <div className="text-[11px] font-mono text-slate-500 break-all">
                        Scope: {item.resource_scope}
                      </div>
                      {item.grant_instructions.length > 0 && (
                        <ul className="list-disc pl-5 text-[11px] text-slate-600 space-y-0.5 pt-1">
                          {item.grant_instructions.map((step, i) => (
                            <li key={i}>{step}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  ))}
                </div>

                {/* Owner Approval / Follow-up Controls */}
                {["AWAITING_APPROVAL", "REQUEST_RAISED", "APPROVED_PENDING_GRANT", "ACCESS_VERIFICATION_PENDING"].includes(
                  selectedDetail.status
                ) && (
                  <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50 space-y-3">
                    <div className="text-[11px] font-bold uppercase text-slate-500">
                      Reviewer &amp; Lifecycle Actions (Advisory Only — Never Modifies Cloud IAM)
                    </div>
                    <input
                      type="text"
                      placeholder="Optional reviewer comments or clarification note..."
                      value={reviewComment}
                      onChange={(e) => setReviewComment(e.target.value)}
                      className="w-full min-h-[40px] px-3 rounded-lg border border-slate-300 bg-white text-xs"
                    />
                    <div className="flex flex-wrap gap-2">
                      {["AWAITING_APPROVAL", "REQUEST_RAISED"].includes(selectedDetail.status) && (
                        <>
                          <button
                            type="button"
                            disabled={actionBusy}
                            onClick={() =>
                              runAction(async () => {
                                const d = await approveAccessRequest(selectedDetail.id, reviewComment);
                                setSelectedDetail(d);
                                setActionMessage("Approval recorded — awaiting cloud IAM grant & verification.");
                              })
                            }
                            className="min-h-[44px] sm:min-h-[36px] px-3 py-1.5 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white font-semibold inline-flex items-center gap-1.5"
                          >
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            <span>Approve Request</span>
                          </button>
                          <button
                            type="button"
                            disabled={actionBusy}
                            onClick={() =>
                              runAction(async () => {
                                const d = await rejectAccessRequest(selectedDetail.id, reviewComment);
                                setSelectedDetail(d);
                                setActionMessage("Request rejected.");
                              })
                            }
                            className="min-h-[44px] sm:min-h-[36px] px-3 py-1.5 rounded-lg bg-rose-700 hover:bg-rose-800 text-white font-semibold inline-flex items-center gap-1.5"
                          >
                            <XCircle className="w-3.5 h-3.5" />
                            <span>Reject</span>
                          </button>
                          <button
                            type="button"
                            disabled={actionBusy || !reviewComment.trim()}
                            onClick={() =>
                              runAction(async () => {
                                const d = await requestMoreAccessInfo(selectedDetail.id, reviewComment);
                                setSelectedDetail(d);
                                setActionMessage("Clarification requested.");
                              })
                            }
                            className="min-h-[44px] sm:min-h-[36px] px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-slate-800 font-semibold inline-flex items-center gap-1.5"
                          >
                            <HelpCircle className="w-3.5 h-3.5" />
                            <span>Request Info</span>
                          </button>
                          <button
                            type="button"
                            disabled={actionBusy}
                            onClick={() =>
                              runAction(async () => {
                                const d = await remindAccessRequest(selectedDetail.id);
                                setSelectedDetail(d);
                                setActionMessage("Reminder queued.");
                              })
                            }
                            className="min-h-[44px] sm:min-h-[36px] px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-slate-800 font-semibold inline-flex items-center gap-1.5"
                          >
                            <Bell className="w-3.5 h-3.5" />
                            <span>Send Reminder ({selectedDetail.reminder_count})</span>
                          </button>
                        </>
                      )}
                      {selectedDetail.email_delivery_status === "FAILED" && (
                        <button
                          type="button"
                          disabled={actionBusy}
                          onClick={() =>
                            runAction(async () => {
                              const d = await retryAccessRequestEmail(selectedDetail.id);
                              setSelectedDetail(d);
                              setActionMessage(`Email retry status: ${d.email_delivery_status}`);
                            })
                          }
                          className="min-h-[44px] sm:min-h-[36px] px-3 py-1.5 rounded-lg border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900 font-semibold inline-flex items-center gap-1.5"
                        >
                          <RefreshCw className="w-3.5 h-3.5" />
                          <span>Retry Email</span>
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() =>
                          runAction(async () => {
                            const res = await revalidateAccessRequest(selectedDetail.id);
                            setSelectedDetail(res.request);
                            setActionMessage(res.message);
                          })
                        }
                        className="min-h-[44px] sm:min-h-[36px] px-3 py-1.5 rounded-lg border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 text-indigo-800 font-semibold inline-flex items-center gap-1.5"
                      >
                        <RefreshCw className="w-3.5 h-3.5" />
                        <span>Recheck Access</span>
                      </button>
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() =>
                          runAction(async () => {
                            const d = await cancelAccessRequest(selectedDetail.id, reviewComment);
                            setSelectedDetail(d);
                            setActionMessage("Request cancelled.");
                          })
                        }
                        className="min-h-[44px] sm:min-h-[36px] px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-slate-600 font-semibold"
                      >
                        Cancel Request
                      </button>
                    </div>
                  </div>
                )}

                {/* Chronological Audit Timeline */}
                <div className="space-y-2">
                  <div className="text-[11px] font-bold uppercase text-slate-500">
                    Audit Timeline
                  </div>
                  <div className="space-y-2 border-l-2 border-slate-200 pl-3 ml-1">
                    {selectedDetail.timeline.map((ev) => (
                      <div key={ev.id} className="space-y-0.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-slate-900">{ev.event_type}</span>
                          <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 text-[10px]">
                            {ev.outcome}
                          </span>
                          <span className="text-[10px] text-slate-400">
                            {formatLocalTimestamp(ev.created_at)}
                          </span>
                        </div>
                        <div className="text-slate-600">{ev.details}</div>
                        <div className="text-[10px] text-slate-400">
                          Actor: {ev.actor_name} {ev.actor_email ? `(${ev.actor_email})` : ""}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
