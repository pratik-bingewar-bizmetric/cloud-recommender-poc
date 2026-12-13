"use client";

import React from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight } from "lucide-react";
import type { ResourceHealthRecord } from "@/types";
import { Page, SortKey } from "@/lib/resourceHierarchy";
import { NULL_LABEL } from "@/lib/availability";
import { TableSkeleton } from "./FinOpsSkeletons";

const HEALTH_LABEL: Record<string, { label: string; cls: string; dot: string }> = {
  healthy: { label: "Healthy", cls: "text-emerald-700", dot: "bg-emerald-500" },
  degraded: { label: "At risk", cls: "text-amber-700", dot: "bg-amber-500" },
  failing: { label: "Unhealthy", cls: "text-rose-700", dot: "bg-rose-500" },
  stopped: { label: "Stopped", cls: "text-slate-600", dot: "bg-slate-400" },
  unmonitored: { label: "Unmonitored", cls: "text-slate-600", dot: "bg-slate-300" },
  unknown: { label: "Unknown", cls: "text-slate-600", dot: "bg-slate-300" },
  not_applicable: { label: "Not applicable", cls: "text-slate-500", dot: "bg-slate-200" },
};

const HEALTH_HINT: Record<string, string> = {
  unknown: "A health signal exists for this resource type, but none was observed.",
  not_applicable: "This resource type has no health signal.",
};

export function costCell(r: ResourceHealthRecord): { text: string; reason: string | null } {
  if (r.estimated_monthly_cost != null) {
    const n = Number(r.estimated_monthly_cost);
    return {
      text: `$${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
      reason: r.pricing_status === "provisional" ? "Provisioned-size catalog estimate" : null,
    };
  }
  return { text: NULL_LABEL, reason: r.pricing_status === "unpriced" ? "No pricing evidence for this resource" : "No cost evidence" };
}

export interface ResourceInventoryTableProps {
  page: Page<ResourceHealthRecord>;
  sortKey: SortKey;
  sortDir: "asc" | "desc";
  onSort: (k: SortKey) => void;
  onPage: (p: number) => void;
  onOpen: (r: ResourceHealthRecord) => void;
  loading?: boolean;
  error?: string | null;
  /** Total inventory, matching count and the page shown are all displayed so they are never confused. */
  totalInventory: number;
  emptyMessage?: string;
}

const SortIcon: React.FC<{ active: boolean; dir: "asc" | "desc" }> = ({ active, dir }) =>
  !active ? <ArrowUpDown className="w-3 h-3 text-slate-300" aria-hidden="true" /> : dir === "asc" ? <ArrowUp className="w-3 h-3" aria-hidden="true" /> : <ArrowDown className="w-3 h-3" aria-hidden="true" />;

/** Resource inventory table with explicit total / matching / shown counts, NULL cells and pagination. */
export const ResourceInventoryTable: React.FC<ResourceInventoryTableProps> = ({
  page,
  sortKey,
  sortDir,
  onSort,
  onPage,
  onOpen,
  loading,
  error,
  totalInventory,
  emptyMessage = "No resources match the current selection and filters.",
}) => {
  if (loading) return <TableSkeleton rows={6} columns={6} />;
  if (error)
    return (
      <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800" data-testid="inventory-error">
        {error}
      </div>
    );

  // A column the provider never reports is not shown (no all-NULL columns).
  const showLifecycle = page.rows.some((r) => r.lifecycle_state);
  const th = (k: SortKey, label: string) => (
    <th scope="col" className="px-3 py-2.5 text-left font-medium" aria-sort={sortKey === k ? (sortDir === "asc" ? "ascending" : "descending") : "none"}>
      <button type="button" onClick={() => onSort(k)} className="inline-flex items-center gap-1 hover:text-navy-900 focus-visible:outline-2 focus-visible:outline-brand-600 rounded">
        {label}
        <SortIcon active={sortKey === k} dir={sortDir} />
      </button>
    </th>
  );

  return (
    <div className="space-y-2" data-testid="resource-inventory">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600" data-testid="inventory-counts">
        <span>
          <strong className="text-navy-900" data-testid="count-matching">{page.total}</strong> matching
          {" · "}
          <span data-testid="count-total">{totalInventory}</span> total inventory
          {page.range && (
            <>
              {" · "}showing <span data-testid="count-shown">{page.range[0]}–{page.range[1]}</span>
            </>
          )}
        </span>
      </div>
      <div className="relative overflow-x-auto rounded-xl border border-slate-200 bg-white">
        <table className="w-full text-sm min-w-[760px]">
          <thead className="bg-slate-50 text-xs text-slate-500">
            <tr>
              {th("name", "Resource")}
              {th("type", "Type")}
              <th scope="col" className="px-3 py-2.5 text-left font-medium">Region</th>
              {showLifecycle && <th scope="col" className="px-3 py-2.5 text-left font-medium">Lifecycle</th>}
              <th scope="col" className="px-3 py-2.5 text-left font-medium">Health</th>
              {th("cost", "Est. monthly cost")}
              <th scope="col" className="px-3 py-2.5 text-left font-medium">Tags</th>
              <th scope="col" className="px-3 py-2.5 text-right font-medium"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {page.rows.map((r, i) => {
              const h = HEALTH_LABEL[r.health_state] ?? HEALTH_LABEL.unknown;
              const c = costCell(r);
              const tagEntries = Object.entries(r.tags ?? {});
              return (
                <tr key={`${r.resource_id}#${i}`} data-testid="resource-row" className="hover:bg-slate-50/70">
                  <td className="px-3 py-2.5 max-w-[280px]">
                    <div className="font-semibold text-navy-900 truncate" title={r.resource_name}>{r.resource_name}</div>
                    <div className="text-[11px] text-slate-400 font-mono truncate" title={r.resource_id}>{r.resource_id}</div>
                  </td>
                  <td className="px-3 py-2.5 font-mono text-xs text-slate-600">{r.native_type}</td>
                  <td className="px-3 py-2.5 text-slate-600">{r.region ?? <span className="text-slate-400" title="Region not reported">{NULL_LABEL}</span>}</td>
                  {showLifecycle && (
                    <td className="px-3 py-2.5 text-slate-600">{r.lifecycle_state ?? <span className="text-slate-400" title="No lifecycle state reported">{NULL_LABEL}</span>}</td>
                  )}
                  <td className="px-3 py-2.5">
                    <span className={`inline-flex items-center gap-1.5 text-xs font-medium ${h.cls}`} title={HEALTH_HINT[r.health_state] ?? r.summary} data-health={r.health_state}>
                      <span className={`w-2 h-2 rounded-full ${h.dot}`} aria-hidden="true" />
                      {h.label}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 tabular-nums">
                    <span className={c.text === NULL_LABEL ? "text-slate-400" : "text-navy-900"} title={c.reason ?? undefined} data-testid="cost-cell">{c.text}</span>
                  </td>
                  <td className="px-3 py-2.5 text-xs text-slate-500">
                    {tagEntries.length === 0 ? <span className="text-slate-400" title="No tags reported">—</span> : tagEntries.slice(0, 2).map(([k, v]) => `${k}=${v}`).join(", ") + (tagEntries.length > 2 ? ` +${tagEntries.length - 2}` : "")}
                  </td>
                  <td className="px-3 py-2.5 text-right">
                    <button type="button" onClick={() => onOpen(r)} aria-label={`View details for ${r.resource_name}`} className="px-2.5 py-1 rounded-lg bg-brand-50 text-brand-700 hover:bg-brand-100 text-xs font-semibold focus-visible:outline-2 focus-visible:outline-brand-600">
                      Details
                    </button>
                  </td>
                </tr>
              );
            })}
            {page.total === 0 && (
              <tr>
                <td colSpan={showLifecycle ? 8 : 7} className="px-3 py-10 text-center text-sm text-slate-500" data-testid="inventory-empty">
                  {totalInventory === 0 ? "No resources were discovered for this scope." : emptyMessage}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {page.pageCount > 1 && (
        <nav aria-label="Pagination" className="flex items-center justify-end gap-2 text-sm">
          <button type="button" onClick={() => onPage(page.page - 1)} disabled={page.page <= 1} aria-label="Previous page" className="p-1.5 rounded-lg border border-slate-200 disabled:opacity-40">
            <ChevronLeft className="w-4 h-4" />
          </button>
          <span className="tabular-nums" data-testid="page-indicator">Page {page.page} of {page.pageCount}</span>
          <button type="button" onClick={() => onPage(page.page + 1)} disabled={page.page >= page.pageCount} aria-label="Next page" className="p-1.5 rounded-lg border border-slate-200 disabled:opacity-40">
            <ChevronRight className="w-4 h-4" />
          </button>
        </nav>
      )}
    </div>
  );
};
