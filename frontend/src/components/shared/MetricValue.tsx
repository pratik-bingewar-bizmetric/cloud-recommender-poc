"use client";

import React from "react";
import { MetricEvidence, MetricFormat, displayText, resolveMetric } from "@/lib/availability";
import { DataAvailabilityIndicator } from "./DataAvailabilityIndicator";

export interface MetricValueProps extends MetricEvidence {
  format: MetricFormat;
  size?: "sm" | "md" | "lg" | "xl";
  /** Show the availability pill beside the value (default true for qualified or NULL values). */
  showIndicator?: boolean;
  className?: string;
  testId?: string;
}

const SIZE: Record<NonNullable<MetricValueProps["size"]>, string> = {
  sm: "text-sm font-semibold",
  md: "text-lg font-bold",
  lg: "text-2xl font-bold",
  xl: "text-[30px] leading-9 font-bold",
};

const SKELETON_H: Record<NonNullable<MetricValueProps["size"]>, string> = {
  sm: "h-4 w-14",
  md: "h-5 w-20",
  lg: "h-7 w-28",
  xl: "h-8 w-32",
};

/**
 * The one place that turns a metric into text.
 *   loading  -> shimmer skeleton (never NULL, never 0)
 *   missing  -> NULL with the reason as tooltip
 *   zero     -> the real zero
 *   partial/estimated/stale -> the value plus an explicit qualifier
 */
export const MetricValue: React.FC<MetricValueProps> = ({
  format,
  size = "lg",
  showIndicator = true,
  className = "",
  testId,
  ...evidence
}) => {
  const r = resolveMetric(evidence);
  if (r.state === "loading") {
    return (
      <span
        role="status"
        aria-label="Loading"
        data-testid={testId ?? "metric-value"}
        data-availability="loading"
        className={`bm-shimmer inline-block rounded ${SKELETON_H[size]} ${className}`}
      />
    );
  }
  const text = displayText(r, format);
  const isNull = r.value === null;
  return (
    <span
      className={`inline-flex flex-wrap items-baseline gap-x-2 gap-y-1 ${className}`}
      data-testid={testId ?? "metric-value"}
      data-availability={r.state}
    >
      <span
        title={isNull ? r.reason : undefined}
        className={`${SIZE[size]} tabular-nums tracking-tight ${isNull ? "text-slate-400" : "text-navy-900"}`}
      >
        {text}
      </span>
      {showIndicator && (isNull || r.qualified) && (
        <DataAvailabilityIndicator
          state={r.state}
          reason={r.reason}
          coverage={r.coverage}
          observedAt={r.observedAt}
        />
      )}
    </span>
  );
};
