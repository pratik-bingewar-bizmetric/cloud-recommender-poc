"use client";

import React from "react";

export interface DonutSegment {
  label: string;
  value: number;
  color?: string;
}

const PALETTE = ["#2563eb", "#7c3aed", "#00a888", "#f06828", "#d97706", "#0891b2", "#64748b"];

/**
 * Dependency-free SVG donut. Only real, positive segments are drawn; with no segments nothing is
 * rendered so an empty chart is never mistaken for a zero-valued one (wrap in ChartCard for NULL).
 */
export const DonutChart: React.FC<{
  segments: DonutSegment[];
  centerLabel?: string;
  centerValue?: string;
  size?: number;
  valueFormatter?: (n: number) => string;
}> = ({ segments, centerLabel, centerValue, size = 160, valueFormatter = (n) => n.toLocaleString("en-US") }) => {
  const data = segments.filter((s) => Number.isFinite(s.value) && s.value > 0);
  if (data.length === 0) return null;
  const total = data.reduce((a, s) => a + s.value, 0);
  const r = 54;
  const c = 2 * Math.PI * r;
  let offset = 0;
  return (
    <div className="flex flex-col sm:flex-row items-center gap-5" data-testid="donut-chart">
      <svg width={size} height={size} viewBox="0 0 140 140" role="img" aria-label="Distribution chart" className="shrink-0">
        <g transform="rotate(-90 70 70)">
          {data.map((s, i) => {
            const len = (s.value / total) * c;
            const el = (
              <circle
                key={s.label}
                cx="70"
                cy="70"
                r={r}
                fill="none"
                stroke={s.color ?? PALETTE[i % PALETTE.length]}
                strokeWidth="18"
                strokeDasharray={`${len} ${c - len}`}
                strokeDashoffset={-offset}
              >
                <title>{`${s.label}: ${valueFormatter(s.value)} (${((s.value / total) * 100).toFixed(1)}%)`}</title>
              </circle>
            );
            offset += len;
            return el;
          })}
        </g>
        {centerValue && (
          <text x="70" y="68" textAnchor="middle" className="fill-navy-900" style={{ fontSize: 16, fontWeight: 700 }}>
            {centerValue}
          </text>
        )}
        {centerLabel && (
          <text x="70" y="84" textAnchor="middle" className="fill-slate-500" style={{ fontSize: 9 }}>
            {centerLabel}
          </text>
        )}
      </svg>
      <ul className="text-xs space-y-1.5 min-w-0 w-full">
        {data.map((s, i) => (
          <li key={s.label} className="flex items-center justify-between gap-3">
            <span className="flex items-center gap-2 min-w-0">
              <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: s.color ?? PALETTE[i % PALETTE.length] }} aria-hidden="true" />
              <span className="truncate text-slate-700">{s.label}</span>
            </span>
            <span className="tabular-nums text-slate-600 shrink-0">
              {valueFormatter(s.value)} <span className="text-slate-400">({((s.value / total) * 100).toFixed(1)}%)</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
};
