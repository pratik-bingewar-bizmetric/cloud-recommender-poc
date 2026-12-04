"use client";

import React from "react";
import { AlertTriangle, CheckCircle2, Loader2, RefreshCw, X } from "lucide-react";

export type StageState = "done" | "active" | "pending";

export interface LoaderStage {
  label: string;
  state: StageState;
}

export interface AnimatedDataLoaderProps {
  title: string;
  /**
   * Only pass stages that reflect real execution state. Without stages an honest indeterminate
   * animation is shown; no percentage is ever displayed or simulated.
   */
  stages?: LoaderStage[];
  error?: string | null;
  timedOut?: boolean;
  onCancel?: () => void;
  onRetry?: () => void;
  className?: string;
}

/** Process indicator for discovery, financial synchronization and similar operations. */
export const AnimatedDataLoader: React.FC<AnimatedDataLoaderProps> = ({
  title,
  stages,
  error,
  timedOut,
  onCancel,
  onRetry,
  className = "",
}) => {
  const failed = Boolean(error) || Boolean(timedOut);
  return (
    <div
      role="status"
      aria-live="polite"
      data-testid="animated-data-loader"
      data-state={failed ? "error" : "loading"}
      className={`rounded-2xl border bg-white p-4 space-y-3 ${failed ? "border-rose-200" : "border-slate-200"} ${className}`}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-sm font-semibold text-navy-900">
          {failed ? (
            <AlertTriangle className="w-4 h-4 text-rose-600" aria-hidden="true" />
          ) : (
            <Loader2 className="w-4 h-4 text-brand-600 animate-spin" aria-hidden="true" />
          )}
          <span>{failed ? (timedOut ? `${title} timed out` : `${title} failed`) : title}</span>
        </div>
        <div className="flex items-center gap-2">
          {failed && onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <RefreshCw className="w-3 h-3" aria-hidden="true" /> Retry
            </button>
          )}
          {!failed && onCancel && (
            <button
              type="button"
              onClick={onCancel}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <X className="w-3 h-3" aria-hidden="true" /> Cancel
            </button>
          )}
        </div>
      </div>
      {failed ? (
        <p className="text-xs text-rose-700">{error ?? "The request did not finish in time. You can retry."}</p>
      ) : stages && stages.length > 0 ? (
        <ol className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
          {stages.map((s) => (
            <li
              key={s.label}
              data-stage-state={s.state}
              className={`inline-flex items-center gap-1.5 ${
                s.state === "done" ? "text-emerald-700" : s.state === "active" ? "text-brand-700 font-semibold" : "text-slate-400"
              }`}
            >
              {s.state === "done" ? (
                <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
              ) : s.state === "active" ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <span className="w-3.5 h-3.5 rounded-full border border-slate-300" aria-hidden="true" />
              )}
              {s.label}
            </li>
          ))}
        </ol>
      ) : (
        <div className="bm-indeterminate h-1 rounded-full bg-slate-100" data-testid="indeterminate-bar" />
      )}
    </div>
  );
};
