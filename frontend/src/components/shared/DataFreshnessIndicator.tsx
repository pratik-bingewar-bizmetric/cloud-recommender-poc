"use client";

import React from "react";
import { Clock } from "lucide-react";

/** Deterministic UTC text (no locale or timezone drift between server and browser). */
export function formatObservedAt(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return null;
  return `${new Date(t).toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

export interface DataFreshnessIndicatorProps {
  observedAt?: string | null;
  label?: string;
  className?: string;
}

/** "Observed <timestamp>" or an honest "Observation time unavailable". */
export const DataFreshnessIndicator: React.FC<DataFreshnessIndicatorProps> = ({
  observedAt,
  label = "Observed",
  className = "",
}) => {
  const text = formatObservedAt(observedAt);
  return (
    <span className={`inline-flex items-center gap-1 text-[11px] text-slate-500 ${className}`} data-testid="data-freshness">
      <Clock className="w-3 h-3" aria-hidden="true" />
      {text ? `${label} ${text}` : "Observation time unavailable"}
    </span>
  );
};
