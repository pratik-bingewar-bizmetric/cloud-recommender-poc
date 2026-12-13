"use client";

import React, { useEffect, useRef } from "react";
import { X } from "lucide-react";
import type { ResourceHealthRecord } from "@/types";
import { NULL_LABEL } from "@/lib/availability";
import { formatObservedAt } from "./DataFreshnessIndicator";
import { costCell } from "./ResourceInventoryTable";

export interface ResourceInventoryDrawerProps {
  resource: ResourceHealthRecord | null;
  onClose: () => void;
  /** User-initiated telemetry inspection (existing read-only monitoring detail). Never called on open. */
  onInspectTelemetry?: (resourceId: string) => void;
}

const Row: React.FC<{ k: string; children: React.ReactNode }> = ({ k, children }) => (
  <div className="flex justify-between gap-4 py-1.5 border-b border-slate-100 last:border-0">
    <dt className="text-xs text-slate-500 shrink-0">{k}</dt>
    <dd className="text-sm text-navy-900 text-right break-all">{children}</dd>
  </div>
);
const Nul: React.FC<{ why: string }> = ({ why }) => (
  <span className="text-slate-400" title={why}>
    {NULL_LABEL}
  </span>
);

/** Right-hand resource detail drawer. Opening it uses only the persisted inventory snapshot. */
export const ResourceInventoryDrawer: React.FC<ResourceInventoryDrawerProps> = ({ resource, onClose, onInspectTelemetry }) => {
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!resource) return;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [resource, onClose]);
  if (!resource) return null;
  const c = costCell(resource);
  const tags = Object.entries(resource.tags ?? {});
  return (
    <div className="fixed inset-0 z-50 flex justify-end" data-testid="resource-drawer-root">
      <button type="button" aria-label="Close details" className="absolute inset-0 bg-navy-950/40" onClick={onClose} tabIndex={-1} />
      <aside role="dialog" aria-modal="true" aria-labelledby="resource-drawer-title" className="relative w-full max-w-md bg-white shadow-2xl overflow-y-auto" data-testid="resource-drawer">
        <header className="sticky top-0 bg-white border-b border-slate-200 px-5 py-4 flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="resource-drawer-title" className="text-lg font-bold text-navy-900 truncate">{resource.resource_name}</h2>
            <p className="text-xs text-slate-500 font-mono truncate">{resource.native_type}</p>
          </div>
          <button ref={closeRef} type="button" onClick={onClose} aria-label="Close" className="p-1.5 rounded-lg hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-brand-600">
            <X className="w-5 h-5" />
          </button>
        </header>
        <div className="p-5 space-y-6">
          <section aria-labelledby="d-overview">
            <h3 id="d-overview" className="text-sm font-semibold text-navy-900 mb-1">Overview</h3>
            <dl>
              <Row k="Resource ID"><span className="font-mono text-xs">{resource.resource_id}</span></Row>
              <Row k="Category">{resource.resource_category ?? <Nul why="No category reported" />}</Row>
              <Row k="Region">{resource.region ?? <Nul why="No region reported" />}</Row>
              <Row k="Parent scope">{resource.parent_scope_id ?? <Nul why="No parent scope reported" />}</Row>
              <Row k="Lifecycle">{resource.lifecycle_state ?? <Nul why="No lifecycle state reported" />}</Row>
              <Row k="Tags">{tags.length ? tags.map(([k, v]) => `${k}=${v}`).join(", ") : <Nul why="No tags reported" />}</Row>
              <Row k="Inventory observed">{formatObservedAt(resource.inventory_observed_at) ?? <Nul why="Observation time not reported" />}</Row>
            </dl>
          </section>
          <section aria-labelledby="d-health">
            <h3 id="d-health" className="text-sm font-semibold text-navy-900 mb-1">Health</h3>
            <dl>
              <Row k="Status">{resource.health_state.replace(/_/g, " ")}</Row>
              <Row k="Evidence">{resource.health_evidence ?? <Nul why="Evidence type not reported" />}</Row>
              <Row k="Source">{resource.telemetry_source}</Row>
              <Row k="Observed">{resource.health_evidence === "observed" ? formatObservedAt(resource.last_checked) ?? <Nul why="No time" /> : <Nul why="No health observation was made" />}</Row>
            </dl>
            <p className="text-xs text-slate-500 mt-2">{resource.summary}</p>
          </section>
          <section aria-labelledby="d-perf">
            <h3 id="d-perf" className="text-sm font-semibold text-navy-900 mb-1">Performance</h3>
            <p className="text-sm text-slate-500">
              <span className="text-slate-400">{NULL_LABEL}</span> — no utilization metrics are stored for this resource.
            </p>
            {onInspectTelemetry && (
              <button type="button" onClick={() => onInspectTelemetry(resource.resource_id)} className="mt-2 px-3 py-1.5 rounded-lg border border-slate-200 text-xs font-semibold text-brand-700 hover:bg-brand-50">
                Inspect telemetry (read-only)
              </button>
            )}
          </section>
          <section aria-labelledby="d-fin">
            <h3 id="d-fin" className="text-sm font-semibold text-navy-900 mb-1">Financial intelligence</h3>
            <dl>
              <Row k="Estimated monthly cost">{c.text === NULL_LABEL ? <Nul why={c.reason ?? "No pricing evidence"} /> : c.text}</Row>
              <Row k="Pricing basis">{resource.pricing_status ?? <Nul why="Pricing status not reported" />}</Row>
              <Row k="Actual billed cost"><Nul why="Per-resource billed cost is not attributable from account-level billing here" /></Row>
            </dl>
            <p className="text-xs text-slate-500 mt-2">
              {resource.pricing_status === "unpriced"
                ? "Cost depends on usage (size, requests, instance type) that discovery does not provide, so no estimate is shown."
                : resource.pricing_status === "verified"
                ? "No-charge resource type: AWS does not bill for it."
                : resource.pricing_status === "provisional"
                ? "Provisioned-size catalog estimate; usage, snapshots and IOPS are excluded."
                : "No cost evidence."}
            </p>
          </section>
          <section aria-labelledby="d-opt">
            <h3 id="d-opt" className="text-sm font-semibold text-navy-900 mb-1">Optimization</h3>
            <p className="text-sm text-slate-500">
              <span className="text-slate-400">{NULL_LABEL}</span> — no deterministic finding is attached to this resource. AI analysis is never started from this panel.
            </p>
          </section>
        </div>
      </aside>
    </div>
  );
};
