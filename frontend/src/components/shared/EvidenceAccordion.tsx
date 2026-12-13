"use client";

import React from "react";
import { ChevronDown } from "lucide-react";

export interface EvidenceAccordionProps {
  title: string;
  summary?: string;
  defaultOpen?: boolean;
  children: React.ReactNode;
  testId?: string;
}

/** Collapsible technical-evidence section (native <details>: keyboard and screen-reader accessible). */
export const EvidenceAccordion: React.FC<EvidenceAccordionProps> = ({ title, summary, defaultOpen = false, children, testId }) => (
  <details
    className="group rounded-2xl border border-slate-200 bg-white"
    open={defaultOpen}
    data-testid={testId ?? "evidence-accordion"}
  >
    <summary className="flex items-center justify-between gap-3 cursor-pointer list-none px-4 py-3 focus-visible:outline-2 focus-visible:outline-brand-600 rounded-2xl">
      <span className="min-w-0">
        <span className="block text-sm font-semibold text-navy-900">{title}</span>
        {summary && <span className="block text-xs text-slate-500 truncate">{summary}</span>}
      </span>
      <ChevronDown className="w-4 h-4 text-slate-500 shrink-0 transition group-open:rotate-180" aria-hidden="true" />
    </summary>
    <div className="px-4 pb-4 pt-1 text-xs text-slate-600 space-y-2 border-t border-slate-100">{children}</div>
  </details>
);
