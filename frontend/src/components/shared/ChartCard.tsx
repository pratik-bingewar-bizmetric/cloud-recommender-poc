"use client";

import React from "react";
import { DataAvailability } from "@/lib/availability";
import { ChartEmptyState } from "./ChartEmptyState";
import { DataAvailabilityIndicator } from "./DataAvailabilityIndicator";
import { ChartSkeleton } from "./FinOpsSkeletons";

export interface ChartCardProps {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
  loading?: boolean;
  /** When set to anything other than available/partial/estimated/stale the body is the empty state. */
  state?: DataAvailability;
  reason?: string | null;
  coverage?: number | null;
  height?: string;
  children?: React.ReactNode;
  testId?: string;
}

const SHOWS_DATA = new Set<DataAvailability>(["available", "verified_zero", "partial_data", "estimated", "stale"]);

/** Card shell for charts: loading skeleton, NULL/empty state, partial-coverage pill, then the chart. */
export const ChartCard: React.FC<ChartCardProps> = ({
  title,
  subtitle,
  actions,
  loading = false,
  state = "available",
  reason,
  coverage,
  height = "h-64",
  children,
  testId,
}) => {
  if (loading) return <ChartSkeleton height={height} title={`Loading ${title.toLowerCase()}`} />;
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs space-y-3" data-testid={testId ?? "chart-card"}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-[15px] font-semibold text-navy-900 truncate">{title}</h3>
          {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {(state === "partial_data" || state === "estimated" || state === "stale") && (
            <DataAvailabilityIndicator state={state} reason={reason} coverage={coverage} />
          )}
          {actions}
        </div>
      </div>
      {SHOWS_DATA.has(state) ? children : <ChartEmptyState state={state} reason={reason} height={height} />}
    </section>
  );
};
