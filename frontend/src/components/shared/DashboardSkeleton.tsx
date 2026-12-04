"use client";

import React from "react";
import { ChartSkeleton, TableSkeleton } from "./FinOpsSkeletons";
import { DashboardGrid } from "./DashboardGrid";

/** KPI card placeholder with the same footprint as MetricCard, to avoid layout shift. */
export const MetricCardSkeleton: React.FC = () => (
  <div
    className="rounded-2xl border border-slate-200 bg-white p-4 flex gap-3"
    role="status"
    aria-label="Loading metric"
    data-testid="metric-card-skeleton"
  >
    <span className="bm-shimmer w-10 h-10 rounded-xl shrink-0" />
    <span className="flex-1 space-y-2">
      <span className="bm-shimmer block h-3 w-24 rounded" />
      <span className="bm-shimmer block h-7 w-32 rounded" />
      <span className="bm-shimmer block h-2.5 w-40 rounded" />
    </span>
  </div>
);

export interface DashboardSkeletonProps {
  kpis?: 2 | 3 | 4 | 6;
  charts?: number;
  tableRows?: number;
}

/** Whole-page skeleton: heading, KPI grid, chart placeholders and a table. Matches final dimensions. */
export const DashboardSkeleton: React.FC<DashboardSkeletonProps> = ({ kpis = 4, charts = 2, tableRows = 5 }) => (
  <div className="space-y-6" role="status" aria-busy="true" aria-label="Loading dashboard" data-testid="dashboard-skeleton">
    <div className="space-y-2">
      <span className="bm-shimmer block h-8 w-64 rounded-lg" />
      <span className="bm-shimmer block h-4 w-40 rounded" />
    </div>
    <DashboardGrid cols={kpis}>
      {Array.from({ length: kpis }).map((_, i) => (
        <MetricCardSkeleton key={i} />
      ))}
    </DashboardGrid>
    {charts > 0 && (
      <DashboardGrid cols={charts >= 3 ? 3 : 2}>
        {Array.from({ length: charts }).map((_, i) => (
          <ChartSkeleton key={i} />
        ))}
      </DashboardGrid>
    )}
    {tableRows > 0 && <TableSkeleton rows={tableRows} columns={5} />}
  </div>
);
