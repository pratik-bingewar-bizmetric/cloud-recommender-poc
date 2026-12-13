"use client";

import React from "react";

export type ResourceStatus =
  | "connected"
  | "healthy"
  | "at_risk"
  | "unhealthy"
  | "standby"
  | "authentication_required"
  | "access_denied"
  | "partially_available"
  | "unknown";

const META: Record<ResourceStatus, { label: string; dot: string; text: string }> = {
  connected: { label: "Connected", dot: "bg-emerald-500", text: "text-emerald-700" },
  healthy: { label: "Healthy", dot: "bg-emerald-500", text: "text-emerald-700" },
  at_risk: { label: "At risk", dot: "bg-amber-500", text: "text-amber-700" },
  unhealthy: { label: "Unhealthy", dot: "bg-rose-500", text: "text-rose-700" },
  standby: { label: "Standby", dot: "bg-slate-400", text: "text-slate-600" },
  authentication_required: { label: "Authentication required", dot: "bg-rose-500", text: "text-rose-700" },
  access_denied: { label: "Access denied", dot: "bg-rose-500", text: "text-rose-700" },
  partially_available: { label: "Partially available", dot: "bg-amber-500", text: "text-amber-700" },
  unknown: { label: "Unknown", dot: "bg-slate-300", text: "text-slate-500" },
};

/** Map a backend status string. Anything unrecognised is Unknown: a missing status is never "healthy". */
export function toResourceStatus(raw: string | null | undefined): ResourceStatus {
  switch ((raw ?? "").toLowerCase()) {
    case "connected":
      return "connected";
    case "healthy":
    case "ok":
      return "healthy";
    case "at_risk":
    case "warning":
    case "degraded":
      return "at_risk";
    case "unhealthy":
    case "critical":
    case "failed":
      return "unhealthy";
    case "standby":
    case "ready_to_connect":
      return "standby";
    case "auth_failed":
    case "authentication_required":
      return "authentication_required";
    case "permission_denied":
    case "access_denied":
      return "access_denied";
    case "partial":
    case "partially_available":
      return "partially_available";
    default:
      return "unknown";
  }
}

export const ResourceStatusIndicator: React.FC<{ status: ResourceStatus; className?: string; detail?: string | null }> = ({
  status,
  className = "",
  detail,
}) => {
  const m = META[status];
  return (
    <span
      className={`inline-flex items-center gap-1.5 text-xs font-medium ${m.text} ${className}`}
      data-testid="resource-status"
      data-status={status}
      title={detail ?? undefined}
    >
      <span className={`w-2 h-2 rounded-full ${m.dot}`} aria-hidden="true" />
      {m.label}
    </span>
  );
};
