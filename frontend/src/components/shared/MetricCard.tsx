"use client";

import React from "react";
import { MetricEvidence, MetricFormat } from "@/lib/availability";
import { MetricValue } from "./MetricValue";
import { MetricTrend } from "./MetricTrend";
import { DataFreshnessIndicator } from "./DataFreshnessIndicator";

export type MetricTone = "blue" | "green" | "amber" | "purple" | "orange" | "teal" | "slate" | "rose";

const TONE_ICON: Record<MetricTone, string> = {
  blue: "bg-blue-50 text-blue-600",
  green: "bg-emerald-50 text-emerald-600",
  amber: "bg-amber-50 text-amber-600",
  purple: "bg-violet-50 text-violet-600",
  orange: "bg-orange-50 text-bm-orange",
  teal: "bg-teal-50 text-bm-teal",
  slate: "bg-slate-100 text-slate-600",
  rose: "bg-rose-50 text-rose-600",
};

export interface MetricCardProps extends MetricEvidence {
  title: string;
  format: MetricFormat;
  icon?: React.ReactNode;
  tone?: MetricTone;
  /** Short supporting description under the value (for example "Sep 2026 · verified"). */
  description?: string;
  /** Comparison values; the trend renders only when both are known and comparable. */
  comparison?: { current: unknown; previous: unknown; goodWhen?: "up" | "down" | "neutral"; periodLabel?: string };
  period?: string;
  source?: string;
  /** Show the observation timestamp line. */
  showFreshness?: boolean;
  /** Layout variant: financial cards use the larger value. */
  variant?: "financial" | "operational" | "inventory" | "optimization";
  onClick?: () => void;
  tooltip?: string;
  testId?: string;
}

/** Premium KPI card: title + icon, large value, supporting line, optional trend, source and freshness. */
export const MetricCard: React.FC<MetricCardProps> = ({
  title,
  format,
  icon,
  tone = "blue",
  description,
  comparison,
  period,
  source,
  showFreshness = false,
  variant = "operational",
  onClick,
  tooltip,
  testId,
  ...evidence
}) => {
  const interactive = typeof onClick === "function";
  const Tag: React.ElementType = interactive ? "button" : "div";
  return (
    <Tag
      type={interactive ? "button" : undefined}
      onClick={onClick}
      title={tooltip}
      data-testid={testId ?? "metric-card"}
      className={`text-left w-full rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs flex gap-3 ${
        interactive ? "hover:border-brand-300 hover:shadow-xs transition focus-visible:outline-2 focus-visible:outline-brand-600" : ""
      }`}
    >
      {icon && (
        <span className={`shrink-0 w-10 h-10 rounded-xl flex items-center justify-center ${TONE_ICON[tone]}`} aria-hidden="true">
          {icon}
        </span>
      )}
      <span className="min-w-0 flex-1 space-y-1">
        <span className="block text-[13px] font-medium text-slate-600 truncate">{title}</span>
        <span className="flex flex-wrap items-center gap-2">
          <MetricValue {...evidence} format={format} size={variant === "financial" ? "xl" : "lg"} />
          {comparison && <MetricTrend {...comparison} />}
        </span>
        {(description || period) && (
          <span className="block text-xs text-slate-500">{[description, period].filter(Boolean).join(" · ")}</span>
        )}
        {(source || showFreshness) && (
          <span className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-slate-400">
            {source && <span>{source}</span>}
            {showFreshness && <DataFreshnessIndicator observedAt={evidence.observedAt} />}
          </span>
        )}
      </span>
    </Tag>
  );
};
