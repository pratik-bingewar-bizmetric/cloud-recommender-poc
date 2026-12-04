"use client";

import React from "react";

export interface PageHeaderProps {
  title: string;
  /** Scope line (connection / account). Keep it short; long prose belongs in a tooltip or drawer. */
  scope?: string | null;
  icon?: React.ReactNode;
  actions?: React.ReactNode;
  children?: React.ReactNode;
}

/** Compact page header: heading, scope, actions and an optional filter row. */
export const PageHeader: React.FC<PageHeaderProps> = ({ title, scope, icon, actions, children }) => (
  <header className="space-y-3" data-testid="page-header">
    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div className="flex items-center gap-3 min-w-0">
        {icon && (
          <span className="shrink-0 w-11 h-11 rounded-xl bg-teal-50 text-bm-teal flex items-center justify-center" aria-hidden="true">
            {icon}
          </span>
        )}
        <div className="min-w-0">
          <h1 className="text-2xl sm:text-[28px] leading-8 font-bold text-navy-900 tracking-tight truncate">{title}</h1>
          {scope && <p className="text-sm text-slate-500 truncate">{scope}</p>}
        </div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2 shrink-0">{actions}</div>}
    </div>
    {children}
  </header>
);
