"use client";

import React, { useCallback, useMemo, useState } from "react";
import { AlertTriangle, PanelLeft, X } from "lucide-react";
import type { MonitoringOverviewResponse, ResourceHealthRecord } from "@/types";
import {
  EMPTY_FILTERS,
  HierarchyNode,
  HierarchyProvider,
  InventoryFilters,
  SortKey,
  applyFilters,
  buildHierarchy,
  findNode,
  nodePath,
  paginate,
  reconcile,
  recordsForNode,
  sortRows,
} from "@/lib/resourceHierarchy";
import { FilterToolbar } from "./shared/FilterToolbar";
import { ResourceHierarchyTree } from "./shared/ResourceHierarchyTree";
import { ResourceInventoryTable } from "./shared/ResourceInventoryTable";
import { ResourceInventoryDrawer } from "./shared/ResourceInventoryDrawer";
import { DashboardSkeleton } from "./shared/DashboardSkeleton";
import { CloudProviderIcon } from "./shared/CloudProviderIcon";
import { formatObservedAt } from "./shared/DataFreshnessIndicator";

export interface ResourceHierarchyExplorerProps {
  provider: "aws" | "azure" | "gcp";
  scopeName: string | null;
  scopeId: string | null;
  overview: MonitoringOverviewResponse | null;
  loading: boolean;
  error?: string | null;
  onInspectTelemetry?: (resourceId: string) => void;
}

const PAGE_SIZE = 25;

/**
 * Resources & Hierarchy Explorer (Design 03). One record list feeds the KPI cards, the tree, the table
 * and the reconciliation check, so the numbers shown can never disagree with the rows.
 */
export const ResourceHierarchyExplorer: React.FC<ResourceHierarchyExplorerProps> = ({
  provider,
  scopeName,
  scopeId,
  overview,
  loading,
  error,
  onInspectTelemetry,
}) => {
  const records: ResourceHealthRecord[] = useMemo(() => overview?.health_records ?? [], [overview]);
  const groups = overview?.resource_groups_summary ?? null;
  const rootLabel = scopeName ? (scopeId && !scopeName.includes(scopeId) ? `${scopeName} (${scopeId})` : scopeName) : scopeId ?? "Scope";
  const root = useMemo(() => buildHierarchy(provider as HierarchyProvider, rootLabel, records, groups ?? []), [provider, rootLabel, records, groups]);

  const [selectedId, setSelectedId] = useState<string>("root");
  const [filters, setFilters] = useState<InventoryFilters>(EMPTY_FILTERS);
  const [sortKey, setSortKey] = useState<SortKey>("name");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [pageNo, setPageNo] = useState(1);
  const [open, setOpen] = useState<ResourceHealthRecord | null>(null);
  const [mobileTree, setMobileTree] = useState(false);

  // A selection that no longer exists (new provider, connection or snapshot) falls back to the root.
  const node: HierarchyNode = findNode(root, selectedId) ?? root;
  const scoped = useMemo(() => recordsForNode(node, records), [node, records]);
  const filtered = useMemo(() => sortRows(applyFilters(scoped, filters), sortKey, sortDir), [scoped, filters, sortKey, sortDir]);
  const page = useMemo(() => paginate(filtered, pageNo, PAGE_SIZE), [filtered, pageNo]);
  const crumbs = nodePath(root, node.id);

  const rc = useMemo(() => reconcile(records, root, groups, overview?.kpis.total_resources ?? null), [records, root, groups, overview]);
  const types = useMemo(() => Array.from(new Set(records.map((r) => r.native_type))).sort(), [records]);
  const regions = useMemo(() => Array.from(new Set(records.map((r) => r.region || "global"))).sort(), [records]);

  const setF = useCallback((patch: Partial<InventoryFilters>) => {
    setFilters((f) => ({ ...f, ...patch }));
    setPageNo(1);
  }, []);
  const select = (n: HierarchyNode) => {
    setSelectedId(n.id);
    setPageNo(1);
    setMobileTree(false);
  };
  const onSort = (k: SortKey) => {
    if (k === sortKey) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    else {
      setSortKey(k);
      setSortDir("asc");
    }
    setPageNo(1);
  };

  if (loading && !overview) return <DashboardSkeleton kpis={4} charts={0} tableRows={6} />;

  const sel = "px-3 py-2 rounded-xl border border-slate-200 bg-white text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600";

  const treePanel = <ResourceHierarchyTree root={root} selectedId={node.id} onSelect={select} />;

  return (
    <div className="space-y-4" data-testid="resource-hierarchy-explorer">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-slate-100">
        <div className="flex items-center gap-2">
          <CloudProviderIcon provider={provider} size="sm" className="border-0 bg-transparent" />
          <h3 className="text-sm font-bold text-navy-900">Resources &amp; Hierarchy Explorer</h3>
          <span className="text-xs text-slate-500">&bull; {rootLabel}</span>
        </div>
        <span className="text-[11px] text-slate-500" data-testid="inventory-observed">
          Snapshot: {formatObservedAt(records[0]?.inventory_observed_at ?? overview?.query_timestamp) ?? "Unavailable"} &bull; {rc.uniqueIds} unique IDs
        </span>
      </div>

      {error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800" data-testid="explorer-error">
          {error}
        </div>
      )}

      {!rc.ok && (
        <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" data-testid="reconcile-warning">
          <div className="flex items-center gap-2 font-semibold">
            <AlertTriangle className="w-4 h-4" aria-hidden="true" /> Inventory counts do not reconcile
          </div>
          <ul className="list-disc ml-6 mt-1 text-xs">
            {rc.problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-col lg:flex-row gap-6 lg:items-start">
        {/* Desktop hierarchy (~28%); on small screens it is a drawer opened by the button below. */}
        <aside className="hidden lg:block lg:w-[28%] shrink-0 rounded-2xl border border-slate-200 bg-white p-4" aria-label="Resource hierarchy" data-testid="hierarchy-panel">
          <h2 className="text-base font-semibold text-navy-900 mb-3">Resource hierarchy</h2>
          {treePanel}
        </aside>

        <section className="min-w-0 w-full lg:w-auto flex-1 space-y-4" data-testid="inventory-panel">
          <button type="button" onClick={() => setMobileTree(true)} className="lg:hidden inline-flex items-center gap-2 px-3 py-2 rounded-xl border border-slate-200 bg-white text-sm font-semibold" data-testid="open-hierarchy">
            <PanelLeft className="w-4 h-4" aria-hidden="true" /> Browse hierarchy
          </button>
          <nav aria-label="Selected scope" className="text-sm text-slate-600 flex flex-wrap items-center gap-1" data-testid="breadcrumb">
            {crumbs.map((c, i) => (
              <React.Fragment key={c.id}>
                {i > 0 && <span aria-hidden="true">/</span>}
                <span className={i === crumbs.length - 1 ? "font-semibold text-navy-900" : ""}>{c.label}</span>
              </React.Fragment>
            ))}
            <span className="ml-2 text-xs text-slate-500">({node.count} resources)</span>
          </nav>
          <FilterToolbar isSnapshot snapshotObservedAt={records[0]?.inventory_observed_at ?? overview?.query_timestamp ?? null}>
            <input type="search" aria-label="Search resources" placeholder="Search resources…" value={filters.search} onChange={(e) => setF({ search: e.target.value })} className={`${sel} w-56`} data-testid="filter-search" />
            <select aria-label="Resource type" value={filters.resourceType} onChange={(e) => setF({ resourceType: e.target.value })} className={sel} data-testid="filter-type">
              <option value="all">All types</option>
              {types.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </select>
            <select aria-label="Region" value={filters.region} onChange={(e) => setF({ region: e.target.value })} className={sel} data-testid="filter-region">
              <option value="all">All regions</option>
              {regions.map((r) => (
                <option key={r} value={r}>{r === "global" ? "Global (no region)" : r}</option>
              ))}
            </select>
            <select aria-label="Health" value={filters.health} onChange={(e) => setF({ health: e.target.value })} className={sel} data-testid="filter-health">
              <option value="all">Any health</option>
              {["healthy", "degraded", "failing", "stopped", "unmonitored", "unknown", "not_applicable"].map((h) => (
                <option key={h} value={h}>{h.replace(/_/g, " ")}</option>
              ))}
            </select>
            <input type="text" aria-label="Tag filter" placeholder="tag or key=value" value={filters.tag} onChange={(e) => setF({ tag: e.target.value })} className={`${sel} w-40`} data-testid="filter-tag" />
          </FilterToolbar>
          <ResourceInventoryTable page={page} sortKey={sortKey} sortDir={sortDir} onSort={onSort} onPage={setPageNo} onOpen={setOpen} loading={false} error={null} totalInventory={records.length} />
        </section>
      </div>

      {mobileTree && (
        <div className="fixed inset-0 z-50 lg:hidden" data-testid="mobile-hierarchy-drawer">
          <button type="button" aria-label="Close hierarchy" className="absolute inset-0 bg-navy-950/40" onClick={() => setMobileTree(false)} tabIndex={-1} />
          <div role="dialog" aria-modal="true" aria-label="Resource hierarchy" className="absolute left-0 top-0 bottom-0 w-[85%] max-w-sm bg-white p-4 overflow-y-auto shadow-2xl">
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-base font-semibold text-navy-900">Resource hierarchy</h2>
              <button type="button" onClick={() => setMobileTree(false)} aria-label="Close" className="p-1.5 rounded-lg hover:bg-slate-100">
                <X className="w-5 h-5" />
              </button>
            </div>
            {treePanel}
          </div>
        </div>
      )}

      <ResourceInventoryDrawer resource={open} onClose={() => setOpen(null)} onInspectTelemetry={onInspectTelemetry} />
    </div>
  );
};
