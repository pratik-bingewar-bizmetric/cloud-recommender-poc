"use client";

import React from "react";
import { CheckCircle2, Loader2, Sparkles } from "lucide-react";

export const AI_STAGES = [
  "Preparing evidence",
  "Analyzing usage",
  "Generating recommendations",
  "Validating structured output",
  "Preparing results",
] as const;

export type AIWorkflowState = "idle" | "running" | "complete" | "error";

export interface AIAnalysisWorkflowProps {
  state: AIWorkflowState;
  /**
   * Index of the stage the backend reports as running, or null when only a single in-flight request
   * is known. Stages before it are shown done only when `completedThrough` says so.
   */
  activeStage?: number | null;
  /** Highest stage index confirmed finished by the backend (inclusive), or null. */
  completedThrough?: number | null;
  message?: string | null;
}

/**
 * AI analysis workflow display. It starts idle and never advances on a timer: stages are marked
 * done only from reported execution state. With just a pending request it shows an indeterminate bar.
 */
export const AIAnalysisWorkflow: React.FC<AIAnalysisWorkflowProps> = ({
  state,
  activeStage = null,
  completedThrough = null,
  message,
}) => {
  const indeterminate = state === "running" && activeStage === null && completedThrough === null;
  return (
    <div
      className="rounded-2xl border border-violet-100 bg-white/80 p-3 space-y-2"
      data-testid="ai-workflow"
      data-state={state}
      role="status"
      aria-live="polite"
    >
      <div className="flex items-center gap-2 text-sm font-semibold text-navy-900">
        <Sparkles className="w-4 h-4 text-accent-purple" aria-hidden="true" />
        AI analysis flow
        <span className="text-xs font-normal text-slate-500">
          {state === "idle" && "Idle: no analysis has been requested."}
          {state === "running" && (message ?? "Running")}
          {state === "complete" && "Complete"}
          {state === "error" && (message ?? "Failed")}
        </span>
      </div>
      {indeterminate ? (
        <div className="bm-indeterminate h-1 rounded-full bg-violet-100" data-testid="indeterminate-bar" />
      ) : (
        <ol className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
          {AI_STAGES.map((label, i) => {
            const done = state === "complete" || (completedThrough !== null && i <= completedThrough);
            const active = state === "running" && activeStage === i && !done;
            return (
              <li
                key={label}
                data-stage-state={done ? "done" : active ? "active" : "pending"}
                className={`inline-flex items-center gap-1.5 ${
                  done ? "text-emerald-700" : active ? "text-accent-purple font-semibold" : "text-slate-400"
                }`}
              >
                {done ? (
                  <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
                ) : active ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <span className="w-3.5 h-3.5 rounded-full border border-slate-300" aria-hidden="true" />
                )}
                {label}
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
};
