"use client";

import React from "react";
import { BarChart3 } from "lucide-react";
import { AVAILABILITY_ACTION, AVAILABILITY_REASON, DataAvailability, NULL_LABEL } from "@/lib/availability";

export interface ChartEmptyStateProps {
  state?: DataAvailability;
  reason?: string | null;
  /** Only pass an action that is actually wired; a label without a handler is not rendered as a button. */
  onAction?: () => void;
  actionLabel?: string;
  height?: string;
}

/** Empty/NULL chart body. An empty chart is never drawn as zero usage. */
export const ChartEmptyState: React.FC<ChartEmptyStateProps> = ({
  state = "no_data_observed",
  reason,
  onAction,
  actionLabel,
  height = "h-56",
}) => {
  const label = actionLabel ?? AVAILABILITY_ACTION[state];
  return (
    <div
      className={`${height} w-full rounded-xl border border-dashed border-slate-200 bg-slate-50/60 flex flex-col items-center justify-center gap-2 px-4 text-center`}
      data-testid="chart-empty-state"
      data-availability={state}
    >
      <BarChart3 className="w-6 h-6 text-slate-300" aria-hidden="true" />
      <p className="text-sm font-semibold text-slate-500">{NULL_LABEL}</p>
      <p className="text-xs text-slate-500 max-w-xs">{reason ?? AVAILABILITY_REASON[state]}</p>
      {onAction && label && (
        <button
          type="button"
          onClick={onAction}
          className="mt-1 px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-xs font-semibold text-brand-700 hover:bg-brand-50"
        >
          {label}
        </button>
      )}
    </div>
  );
};
