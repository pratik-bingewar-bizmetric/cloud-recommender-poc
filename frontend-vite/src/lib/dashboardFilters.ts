/**
 * Shared filter contract (U6.2). Every dependent KPI, chart, table and drill-down must be keyed by
 * the same filter object so a response can never be shown under a different scope or interval.
 * The internal connection UUID is deliberately separate from the provider scope identifier.
 */
import type { RangeId, Granularity } from "./dateRanges";

export interface DashboardFilters {
  provider: "aws" | "azure" | "gcp" | "databricks" | null;
  /** Internal connection UUID (never a provider account id). */
  connectionId: string | null;
  /** Provider account / subscription / project / workspace id. */
  scopeId: string | null;
  resourceScope?: string | null;
  region?: string | null;
  service?: string | null;
  resourceType?: string | null;
  model?: string | null;
  rangeId: RangeId;
  /** Inclusive UTC start. */
  start: string | null;
  /** Exclusive UTC end. */
  end: string | null;
  granularity: Granularity | null;
}

/** Deterministic cache/dedupe key. Any change to scope, connection or interval changes the key. */
export function filterKey(f: DashboardFilters, resource = ""): string {
  const parts: Array<[string, string | null | undefined]> = [
    ["r", resource],
    ["p", f.provider],
    ["c", f.connectionId],
    ["s", f.scopeId],
    ["rs", f.resourceScope],
    ["rg", f.region],
    ["sv", f.service],
    ["rt", f.resourceType],
    ["m", f.model],
    ["id", f.rangeId],
    ["a", f.start],
    ["b", f.end],
    ["g", f.granularity],
  ];
  return parts.map(([k, v]) => `${k}=${v ?? ""}`).join("|");
}

/** Changing filters only ever reads persisted data; paid or AI actions are never part of a filter change. */
export const FILTER_CHANGE_TRIGGERS_PAID_CALLS = false as const;
