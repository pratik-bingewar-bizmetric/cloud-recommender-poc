"use client";

import React from "react";
import { AlertTriangle, Clock, Info, Lock, WifiOff } from "lucide-react";
import { AVAILABILITY_REASON, DataAvailability } from "@/lib/availability";

const SHORT_LABEL: Record<DataAvailability, string> = {
  available: "Available",
  verified_zero: "Confirmed zero",
  no_data_observed: "No data observed",
  no_datapoints: "No datapoints",
  not_queried: "Not queried",
  partial_data: "Partial",
  estimated: "Estimated",
  stale: "Stale",
  approval_required: "Approval required",
  authentication_required: "Authentication required",
  access_denied: "Access denied",
  compute_unavailable: "Compute unavailable",
  unsupported: "Unsupported",
  provider_error: "Provider error",
  network_error: "Network error",
  loading: "Loading",
};

const TONE: Record<DataAvailability, string> = {
  available: "bg-emerald-50 text-emerald-700 border-emerald-200",
  verified_zero: "bg-emerald-50 text-emerald-700 border-emerald-200",
  no_data_observed: "bg-slate-100 text-slate-600 border-slate-200",
  no_datapoints: "bg-slate-100 text-slate-600 border-slate-200",
  not_queried: "bg-slate-100 text-slate-600 border-slate-200",
  partial_data: "bg-amber-50 text-amber-800 border-amber-200",
  estimated: "bg-indigo-50 text-indigo-700 border-indigo-200",
  stale: "bg-amber-50 text-amber-800 border-amber-200",
  approval_required: "bg-violet-50 text-violet-700 border-violet-200",
  authentication_required: "bg-rose-50 text-rose-700 border-rose-200",
  access_denied: "bg-rose-50 text-rose-700 border-rose-200",
  compute_unavailable: "bg-amber-50 text-amber-800 border-amber-200",
  unsupported: "bg-slate-100 text-slate-600 border-slate-200",
  provider_error: "bg-rose-50 text-rose-700 border-rose-200",
  network_error: "bg-rose-50 text-rose-700 border-rose-200",
  loading: "bg-slate-100 text-slate-500 border-slate-200",
};

const iconFor = (s: DataAvailability) => {
  if (s === "access_denied" || s === "authentication_required" || s === "approval_required") return Lock;
  if (s === "network_error") return WifiOff;
  if (s === "stale") return Clock;
  if (s === "partial_data" || s === "provider_error" || s === "compute_unavailable") return AlertTriangle;
  return Info;
};

export interface DataAvailabilityIndicatorProps {
  state: DataAvailability;
  reason?: string | null;
  /** 0..1 share covered; shown for partial evidence. */
  coverage?: number | null;
  observedAt?: string | null;
  /** Render nothing for fully available values (default). */
  hideWhenAvailable?: boolean;
  className?: string;
}

/** Compact pill explaining why a metric is NULL, partial, estimated or stale. The reason is the tooltip. */
export const DataAvailabilityIndicator: React.FC<DataAvailabilityIndicatorProps> = ({
  state,
  reason,
  coverage,
  observedAt,
  hideWhenAvailable = true,
  className = "",
}) => {
  if (state === "loading") return null;
  if (hideWhenAvailable && (state === "available" || state === "verified_zero")) return null;
  const Icon = iconFor(state);
  const pct = coverage != null && Number.isFinite(coverage) ? ` ${Math.round(coverage * 100)}%` : "";
  const obs = state === "stale" && observedAt ? ` · ${observedAt.slice(0, 10)}` : "";
  const tooltip = reason ?? AVAILABILITY_REASON[state];
  return (
    <span
      title={tooltip}
      data-testid="data-availability"
      data-availability={state}
      className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md border text-[11px] font-medium leading-none ${TONE[state]} ${className}`}
    >
      <Icon className="w-3 h-3 shrink-0" aria-hidden="true" />
      <span>
        {SHORT_LABEL[state]}
        {state === "partial_data" ? pct : ""}
        {obs}
      </span>
    </span>
  );
};
