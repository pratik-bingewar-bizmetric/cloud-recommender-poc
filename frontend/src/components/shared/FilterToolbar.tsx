"use client";

import React from "react";
import { Database } from "lucide-react";
import { DataFreshnessIndicator } from "./DataFreshnessIndicator";

export interface FilterToolbarProps {
  /** Date selector and other controls. */
  children?: React.ReactNode;
  /** Inventory pages show the snapshot time instead of a date range. */
  snapshotObservedAt?: string | null;
  isSnapshot?: boolean;
  /** Number of filters that differ from their defaults, for a quiet summary. */
  right?: React.ReactNode;
}

/**
 * Horizontal filter strip. Filter changes only re-read persisted data; they never start paid
 * provider retrievals or AI generation, which stay behind their own approval actions.
 */
export const FilterToolbar: React.FC<FilterToolbarProps> = ({ children, snapshotObservedAt, isSnapshot = false, right }) => (
  <div
    className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3"
    data-testid="filter-toolbar"
  >
    <div className="flex flex-wrap items-center gap-2">
      {isSnapshot && (
        <span className="inline-flex items-center gap-2 text-sm text-slate-600" data-testid="inventory-snapshot-note">
          <Database className="w-4 h-4 text-slate-500" aria-hidden="true" />
          Current inventory snapshot
          <DataFreshnessIndicator observedAt={snapshotObservedAt} />
        </span>
      )}
      {children}
    </div>
    {right && <div className="flex items-center gap-2">{right}</div>}
  </div>
);
