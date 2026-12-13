"use client";

import React, { useState } from "react";
import { CalendarDays } from "lucide-react";
import { DateContext, RangeId, rangeOptions } from "@/lib/dateRanges";

export interface DateRangeSelectorProps {
  context: DateContext;
  value: RangeId;
  onChange: (id: RangeId, custom?: { start: string; end: string } | null) => void;
  /** Hide options the current data source cannot serve (for example latest billing period without any). */
  hide?: RangeId[];
  disabled?: boolean;
}

/**
 * Range picker limited to the options valid for the page's data context. Inventory pages are
 * snapshots, so they get no selector at all. Custom range uses inclusive start / inclusive end days,
 * converted to the half-open [start, end+1 day) UTC interval before use.
 */
export const DateRangeSelector: React.FC<DateRangeSelectorProps> = ({ context, value, onChange, hide = [], disabled }) => {
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const options = rangeOptions(context).filter((o) => !hide.includes(o.id));
  if (options.length === 0) return null;

  const applyCustom = (s: string, e: string) => {
    if (!s || !e || e < s) return;
    const endExclusive = new Date(Date.parse(`${e}T00:00:00Z`) + 86_400_000).toISOString();
    onChange("custom", { start: `${s}T00:00:00.000Z`, end: endExclusive });
  };

  return (
    <div className="flex flex-wrap items-center gap-2" data-testid="date-range-selector">
      <label className="inline-flex items-center gap-2 px-3 py-1.5 rounded-xl border border-slate-200 bg-white text-sm text-slate-700">
        <CalendarDays className="w-4 h-4 text-slate-500" aria-hidden="true" />
        <span className="sr-only">Date range</span>
        <select
          value={value}
          disabled={disabled}
          onChange={(e) => {
            const id = e.target.value as RangeId;
            if (id === "custom") onChange("custom", null);
            else onChange(id, null);
          }}
          className="bg-transparent text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 rounded"
          aria-label="Date range"
        >
          {options.map((o) => (
            <option key={o.id} value={o.id}>
              {o.label}
            </option>
          ))}
        </select>
      </label>
      {value === "custom" && (
        <div className="inline-flex items-center gap-1.5 text-sm">
          <input
            type="date"
            aria-label="Custom range start"
            value={start}
            onChange={(e) => {
              setStart(e.target.value);
              applyCustom(e.target.value, end);
            }}
            className="px-2 py-1 rounded-lg border border-slate-200 bg-white"
          />
          <span className="text-slate-400">to</span>
          <input
            type="date"
            aria-label="Custom range end"
            value={end}
            onChange={(e) => {
              setEnd(e.target.value);
              applyCustom(start, e.target.value);
            }}
            className="px-2 py-1 rounded-lg border border-slate-200 bg-white"
          />
        </div>
      )}
    </div>
  );
};
