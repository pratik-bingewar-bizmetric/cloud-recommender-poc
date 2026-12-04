/**
 * Provider-aware resource hierarchy, filtering and count reconciliation (U6.3).
 *
 * Everything is derived from one record list (the monitoring overview's health_records, which carry
 * their group id, region, category and cost from the backend), so the tree, the table, the KPI cards
 * and the group totals can never disagree. No hierarchy level is invented: a resource without a known
 * parent goes to an explicit "Unassigned" node and is never dropped.
 */
import type { ResourceGroupMonitoringSummary, ResourceHealthRecord } from "../types";
import { toFiniteNumber } from "./financials";

export type HierarchyProvider = "aws" | "azure" | "gcp" | "databricks";
export type NodeKind = "root" | "region" | "category" | "group" | "unassigned";

export interface HierarchyNode {
  id: string;
  label: string;
  kind: NodeKind;
  count: number;
  children: HierarchyNode[];
  /** Predicate fields used to select this node's resources. */
  match: { region?: string | null; category?: string | null; groupId?: string | null; all?: boolean };
}

export const GLOBAL_REGION = "global";
const UNASSIGNED = "unassigned";

const regionLabel = (r: string) => (r === GLOBAL_REGION ? "Global (no region)" : r);
const titleCase = (s: string) => s.replace(/[_-]/g, " ").replace(/^\w/, (c) => c.toUpperCase());

/** One record per resource row. Duplicate ids are kept (and reported by reconcile) rather than hidden. */
export function buildHierarchy(
  provider: HierarchyProvider,
  rootLabel: string,
  records: ReadonlyArray<ResourceHealthRecord>,
  groups: ReadonlyArray<ResourceGroupMonitoringSummary> = []
): HierarchyNode {
  const root: HierarchyNode = {
    id: "root",
    label: rootLabel,
    kind: "root",
    count: records.length,
    children: [],
    match: { all: true },
  };

  if (provider === "aws") {
    const byRegion = new Map<string, Map<string, number>>();
    for (const r of records) {
      const region = r.region || GLOBAL_REGION;
      const cat = r.resource_category || UNASSIGNED;
      const m = byRegion.get(region) ?? new Map<string, number>();
      m.set(cat, (m.get(cat) ?? 0) + 1);
      byRegion.set(region, m);
    }
    // Global resources first, then regions alphabetically.
    const regions = Array.from(byRegion.keys()).sort((a, b) =>
      a === GLOBAL_REGION ? -1 : b === GLOBAL_REGION ? 1 : a.localeCompare(b)
    );
    for (const region of regions) {
      const cats = byRegion.get(region)!;
      const children: HierarchyNode[] = Array.from(cats.entries())
        .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
        .map(([cat, n]) => ({
          id: `region:${region}/category:${cat}`,
          label: cat === UNASSIGNED ? "Unassigned (no category)" : titleCase(cat),
          kind: cat === UNASSIGNED ? ("unassigned" as const) : ("category" as const),
          count: n,
          children: [],
          match: { region, category: cat === UNASSIGNED ? null : cat },
        }));
      root.children.push({
        id: `region:${region}`,
        label: regionLabel(region),
        kind: "region",
        count: children.reduce((a, c) => a + c.count, 0),
        children,
        match: { region },
      });
    }
    return root;
  }

  // Azure (resource group), GCP (project / folder), others: one level below the scope, keyed by the
  // backend group id. Records with no group id go to Unassigned.
  const names = new Map(groups.map((g) => [g.group_id, g.group_name]));
  const counts = new Map<string, number>();
  for (const r of records) {
    const gid = r.group_id || UNASSIGNED;
    counts.set(gid, (counts.get(gid) ?? 0) + 1);
  }
  root.children = Array.from(counts.entries())
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([gid, n]) => ({
      id: `group:${gid}`,
      label: gid === UNASSIGNED ? "Unassigned (no resource group or project)" : names.get(gid) ?? gid,
      kind: gid === UNASSIGNED ? ("unassigned" as const) : ("group" as const),
      count: n,
      children: [],
      match: { groupId: gid === UNASSIGNED ? null : gid },
    }));
  return root;
}

export function findNode(root: HierarchyNode, id: string): HierarchyNode | null {
  if (root.id === id) return root;
  for (const c of root.children) {
    const f = findNode(c, id);
    if (f) return f;
  }
  return null;
}

/** Breadcrumb from the root to a node. */
export function nodePath(root: HierarchyNode, id: string): HierarchyNode[] {
  if (root.id === id) return [root];
  for (const c of root.children) {
    const p = nodePath(c, id);
    if (p.length) return [root, ...p];
  }
  return [];
}

export function recordsForNode(node: HierarchyNode, records: ReadonlyArray<ResourceHealthRecord>): ResourceHealthRecord[] {
  const m = node.match;
  if (m.all) return [...records];
  return records.filter((r) => {
    if (m.region !== undefined && (r.region || GLOBAL_REGION) !== m.region) return false;
    if (m.category !== undefined) {
      const cat = r.resource_category || null;
      if (cat !== m.category) return false;
    }
    if (m.groupId !== undefined) {
      const g = r.group_id || null;
      if (g !== m.groupId) return false;
    }
    return true;
  });
}

/** Tree search: keeps nodes whose label matches or that have a matching descendant. */
export function filterTree(root: HierarchyNode, query: string): HierarchyNode {
  const q = query.trim().toLowerCase();
  if (!q) return root;
  const walk = (n: HierarchyNode): HierarchyNode | null => {
    const kids = n.children.map(walk).filter((x): x is HierarchyNode => x !== null);
    if (n.label.toLowerCase().includes(q) || kids.length > 0 || n.kind === "root") {
      return { ...n, children: n.label.toLowerCase().includes(q) ? n.children : kids };
    }
    return null;
  };
  return walk(root) ?? { ...root, children: [] };
}

export interface InventoryFilters {
  search: string;
  resourceType: string | "all";
  region: string | "all";
  health: string | "all";
  /** "key" or "key=value". */
  tag: string;
}

export const EMPTY_FILTERS: InventoryFilters = { search: "", resourceType: "all", region: "all", health: "all", tag: "" };

export function applyFilters(rows: ReadonlyArray<ResourceHealthRecord>, f: InventoryFilters): ResourceHealthRecord[] {
  const q = f.search.trim().toLowerCase();
  const [tagKey, tagVal] = f.tag.split("=");
  return rows.filter((r) => {
    if (q && !`${r.resource_name} ${r.native_type} ${r.resource_id}`.toLowerCase().includes(q)) return false;
    if (f.resourceType !== "all" && r.native_type !== f.resourceType) return false;
    if (f.region !== "all" && (r.region || GLOBAL_REGION) !== f.region) return false;
    if (f.health !== "all" && r.health_state !== f.health) return false;
    if (tagKey) {
      const t = r.tags ?? {};
      if (!(tagKey in t)) return false;
      if (tagVal !== undefined && tagVal !== "" && t[tagKey] !== tagVal) return false;
    }
    return true;
  });
}

export type SortKey = "name" | "type" | "cost";

/** Cost sort puts unknown (null) costs last in both directions: unknown is not cheap and not expensive. */
export function sortRows(rows: ReadonlyArray<ResourceHealthRecord>, key: SortKey, dir: "asc" | "desc"): ResourceHealthRecord[] {
  const sign = dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    if (key === "cost") {
      const ca = toFiniteNumber(a.estimated_monthly_cost);
      const cb = toFiniteNumber(b.estimated_monthly_cost);
      if (ca === null && cb === null) return a.resource_name.localeCompare(b.resource_name);
      if (ca === null) return 1;
      if (cb === null) return -1;
      return (ca - cb) * sign || a.resource_name.localeCompare(b.resource_name);
    }
    const va = key === "name" ? a.resource_name : a.native_type;
    const vb = key === "name" ? b.resource_name : b.native_type;
    return va.localeCompare(vb) * sign;
  });
}

export interface Page<T> {
  rows: T[];
  page: number;
  pageSize: number;
  pageCount: number;
  total: number;
  /** 1-based inclusive range shown, or null for an empty result. */
  range: [number, number] | null;
}

export function paginate<T>(rows: ReadonlyArray<T>, page: number, pageSize: number): Page<T> {
  const total = rows.length;
  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  const p = Math.min(Math.max(1, page), pageCount);
  const start = (p - 1) * pageSize;
  const slice = rows.slice(start, start + pageSize);
  return {
    rows: slice,
    page: p,
    pageSize,
    pageCount,
    total,
    range: total === 0 ? null : [start + 1, start + slice.length],
  };
}

export interface HealthDistribution {
  healthy: number;
  degraded: number;
  failing: number;
  stopped: number;
  unmonitored: number;
  unknown: number;
  not_applicable: number;
}

export function healthDistribution(rows: ReadonlyArray<ResourceHealthRecord>): HealthDistribution {
  const d: HealthDistribution = { healthy: 0, degraded: 0, failing: 0, stopped: 0, unmonitored: 0, unknown: 0, not_applicable: 0 };
  for (const r of rows) d[r.health_state] += 1;
  return d;
}

export interface Reconciliation {
  total: number;
  uniqueIds: number;
  duplicateIds: string[];
  treeTotal: number;
  groupSummaryTotal: number | null;
  healthTotal: number;
  ok: boolean;
  problems: string[];
}

/** Cross-checks every count the page shows. Problems are surfaced, never silently merged. */
export function reconcile(
  records: ReadonlyArray<ResourceHealthRecord>,
  root: HierarchyNode,
  groups: ReadonlyArray<ResourceGroupMonitoringSummary> | null,
  kpiTotal?: number | null
): Reconciliation {
  const seen = new Set<string>();
  const dups = new Set<string>();
  for (const r of records) {
    if (seen.has(r.resource_id)) dups.add(r.resource_id);
    seen.add(r.resource_id);
  }
  const leafTotal = root.children.reduce((a, c) => a + (c.children.length ? c.children.reduce((x, y) => x + y.count, 0) : c.count), 0);
  const groupTotal = groups ? groups.reduce((a, g) => a + g.resource_count, 0) : null;
  const dist = healthDistribution(records);
  const healthTotal = Object.values(dist).reduce((a, b) => a + b, 0);
  const problems: string[] = [];
  if (dups.size > 0) problems.push(`${dups.size} duplicate resource id(s): the same resource is listed more than once.`);
  if (leafTotal !== records.length) problems.push(`Tree total (${leafTotal}) differs from the record count (${records.length}).`);
  if (groupTotal !== null && groupTotal !== records.length) problems.push(`Group summaries total (${groupTotal}) differs from the record count (${records.length}).`);
  if (healthTotal !== records.length) problems.push(`Health distribution total (${healthTotal}) differs from the record count (${records.length}).`);
  if (kpiTotal != null && kpiTotal !== records.length) problems.push(`KPI total (${kpiTotal}) differs from the record count (${records.length}).`);
  return {
    total: records.length,
    uniqueIds: seen.size,
    duplicateIds: Array.from(dups),
    treeTotal: leafTotal,
    groupSummaryTotal: groupTotal,
    healthTotal,
    ok: problems.length === 0,
    problems,
  };
}
