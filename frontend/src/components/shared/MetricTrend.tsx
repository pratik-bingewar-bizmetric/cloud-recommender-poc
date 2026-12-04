"use client";

import React from "react";
import { ArrowDownRight, ArrowUpRight } from "lucide-react";
import { trendPercent } from "@/lib/availability";

export interface MetricTrendProps {
  current: unknown;
  previous: unknown;
  /** Which direction is favourable. Costs: "down". Savings/usage: "up". */
  goodWhen?: "up" | "down" | "neutral";
  periodLabel?: string;
}

/** Renders only when both periods are known and comparable; otherwise renders nothing (no fake trend). */
export const MetricTrend: React.FC<MetricTrendProps> = ({ current, previous, goodWhen = "neutral", periodLabel }) => {
  const pct = trendPercent(current, previous);
  if (pct === null) return null;
  const up = pct >= 0;
  const good = goodWhen === "neutral" ? null : goodWhen === "up" ? up : !up;
  const tone = good === null ? "text-slate-600 bg-slate-100" : good ? "text-emerald-700 bg-emerald-50" : "text-rose-700 bg-rose-50";
  const Icon = up ? ArrowUpRight : ArrowDownRight;
  return (
    <span
      data-testid="metric-trend"
      className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-md text-[11px] font-semibold ${tone}`}
      title={periodLabel ? `Change versus ${periodLabel}` : "Change versus the previous comparable period"}
    >
      <Icon className="w-3 h-3" aria-hidden="true" />
      {Math.abs(pct)}%
    </span>
  );
};
