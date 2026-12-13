/**
 * Canonical data-availability contract (U6.2).
 *
 * One vocabulary for "do we have this number?" shared by every KPI, chart and table.
 * Rules:
 *  - a finite value with state `available` / `verified_zero` is shown as-is (a confirmed 0 stays 0);
 *  - `partial_data` / `estimated` / `stale` show the value together with an explicit qualifier;
 *  - every other state shows NULL plus a reason; the value (if any) is ignored;
 *  - `loading` is never NULL and never 0: it renders a skeleton;
 *  - a missing value (null/undefined/""/NaN) is NULL, never 0.
 */
import { toFiniteNumber } from "./financials";

export type DataAvailability =
  | "available"
  | "verified_zero"
  | "no_data_observed"
  | "no_datapoints"
  | "not_queried"
  | "partial_data"
  | "estimated"
  | "stale"
  | "approval_required"
  | "authentication_required"
  | "access_denied"
  | "compute_unavailable"
  | "unsupported"
  | "provider_error"
  | "network_error"
  | "loading";

export const NULL_LABEL = "NULL";

/** States that still carry a displayable value, always with a qualifier. */
export const QUALIFIED_STATES: ReadonlySet<DataAvailability> = new Set<DataAvailability>([
  "partial_data",
  "estimated",
  "stale",
]);

export const AVAILABILITY_REASON: Record<DataAvailability, string> = {
  available: "Value reported by the provider.",
  verified_zero: "Provider confirmed a zero value.",
  no_data_observed: "No data observed for this period.",
  no_datapoints: "The provider returned no datapoints; this is not proof of zero usage.",
  not_queried: "This source has not been queried yet.",
  partial_data: "Partial evidence: only part of the period or scope is covered.",
  estimated: "Estimated, not provider-billed.",
  stale: "Last known value; it has not been refreshed recently.",
  approval_required: "Approval required before this source can be retrieved.",
  authentication_required: "Authentication required.",
  access_denied: "Access denied: review the permissions of this connection.",
  compute_unavailable: "Compute (for example a SQL warehouse) is unavailable.",
  unsupported: "Not supported by this provider or metric.",
  provider_error: "The provider returned an error.",
  network_error: "The provider could not be reached.",
  loading: "Loading.",
};

/** Suggested next action per state. Only actions that exist in the app should be wired to these labels. */
export const AVAILABILITY_ACTION: Partial<Record<DataAvailability, string>> = {
  no_data_observed: "Select another date range",
  not_queried: "View existing evidence",
  approval_required: "View retrieval plan",
  authentication_required: "Reconnect",
  access_denied: "Review permissions",
};

export interface MetricEvidence {
  value: unknown;
  state?: DataAvailability | string | null;
  /** 0..1 share of the requested period/scope that is covered. */
  coverage?: number | null;
  /** ISO timestamp the value was observed (required to display stale values honestly). */
  observedAt?: string | null;
  reason?: string | null;
}

export interface ResolvedMetric {
  state: DataAvailability;
  /** Null whenever the value must not be shown. */
  value: number | null;
  reason: string;
  qualified: boolean;
  coverage: number | null;
  observedAt: string | null;
}

/** Backend source-state strings (T1.3 and earlier) mapped onto the canonical states. */
const STATE_ALIASES: Record<string, DataAvailability> = {
  available: "available",
  verified_zero: "verified_zero",
  no_data: "no_data_observed",
  no_data_observed: "no_data_observed",
  no_datapoints: "no_datapoints",
  not_queried: "not_queried",
  partial: "partial_data",
  partial_data: "partial_data",
  estimated: "estimated",
  stale: "stale",
  approval_required: "approval_required",
  authentication_required: "authentication_required",
  auth_required: "authentication_required",
  unauthenticated: "authentication_required",
  access_denied: "access_denied",
  permission_denied: "access_denied",
  compute_unavailable: "compute_unavailable",
  warehouse_unavailable: "compute_unavailable",
  unsupported: "unsupported",
  provider_error: "provider_error",
  error: "provider_error",
  network_error: "network_error",
  loading: "loading",
};

export function normalizeAvailability(raw: string | null | undefined): DataAvailability | null {
  if (!raw) return null;
  return STATE_ALIASES[raw.trim().toLowerCase()] ?? null;
}

/** Resolve what to show for one metric. Never turns a missing value into zero. */
export function resolveMetric(e: MetricEvidence): ResolvedMetric {
  const declared = normalizeAvailability(e.state ?? undefined);
  const num = toFiniteNumber(e.value);
  const base = { coverage: e.coverage ?? null, observedAt: e.observedAt ?? null };

  if (declared === "loading") {
    return { ...base, state: "loading", value: null, reason: AVAILABILITY_REASON.loading, qualified: false };
  }
  if (declared && QUALIFIED_STATES.has(declared)) {
    // A qualified state without a value is NULL; a stale value also needs its observation time.
    if (num === null || (declared === "stale" && !e.observedAt)) {
      return { ...base, state: declared, value: null, reason: e.reason ?? AVAILABILITY_REASON[declared], qualified: false };
    }
    return { ...base, state: declared, value: num, reason: e.reason ?? AVAILABILITY_REASON[declared], qualified: true };
  }
  if (declared && declared !== "available" && declared !== "verified_zero") {
    return { ...base, state: declared, value: null, reason: e.reason ?? AVAILABILITY_REASON[declared], qualified: false };
  }
  if (num === null) {
    const state: DataAvailability = declared ?? "no_data_observed";
    return { ...base, state, value: null, reason: e.reason ?? AVAILABILITY_REASON[state], qualified: false };
  }
  const state: DataAvailability = declared ?? (num === 0 ? "verified_zero" : "available");
  return { ...base, state, value: num, reason: e.reason ?? AVAILABILITY_REASON[state], qualified: false };
}

export type MetricKind = "currency" | "number" | "tokens" | "percent" | "duration_ms" | "bytes";

export interface MetricFormat {
  kind: MetricKind;
  currency?: string;
  digits?: number;
  compact?: boolean;
}

/** Format a value that is known to be present. Callers must resolve availability first. */
export function formatKnownValue(v: number, f: MetricFormat): string {
  const digits = f.digits;
  const compact = f.compact ?? false;
  switch (f.kind) {
    case "currency": {
      const d = digits ?? (Math.abs(v) >= 1000 ? 0 : 2);
      return new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: f.currency ?? "USD",
        minimumFractionDigits: d,
        maximumFractionDigits: d,
        notation: compact ? "compact" : "standard",
      }).format(v);
    }
    case "tokens":
    case "number":
      return new Intl.NumberFormat("en-US", {
        maximumFractionDigits: digits ?? (compact ? 2 : 0),
        notation: compact ? "compact" : "standard",
      }).format(v);
    case "percent":
      return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: digits ?? 1 }).format(v)}%`;
    case "duration_ms":
      return v >= 1000 ? `${(v / 1000).toFixed(digits ?? 2)} s` : `${v.toFixed(digits ?? 0)} ms`;
    case "bytes": {
      const units = ["B", "KB", "MB", "GB", "TB"];
      let n = v;
      let i = 0;
      while (Math.abs(n) >= 1024 && i < units.length - 1) {
        n /= 1024;
        i += 1;
      }
      return `${n.toFixed(digits ?? (i === 0 ? 0 : 1))} ${units[i]}`;
    }
  }
}

/** Display text for a resolved metric: the formatted value, or NULL. Loading yields null (render a skeleton). */
export function displayText(r: ResolvedMetric, f: MetricFormat): string | null {
  if (r.state === "loading") return null;
  if (r.value === null) return NULL_LABEL;
  return formatKnownValue(r.value, f);
}

/** Sum of the known values; null when none is known (never 0 for "nothing known"). */
export function sumKnown(values: ReadonlyArray<unknown>): number | null {
  let seen = false;
  let total = 0;
  for (const v of values) {
    const n = toFiniteNumber(v);
    if (n === null) continue;
    seen = true;
    total += n;
  }
  return seen ? total : null;
}

/** Ratio in percent; null when either side is unknown or the denominator is not positive. */
export function ratioPercent(part: unknown, whole: unknown, digits = 1): number | null {
  const p = toFiniteNumber(part);
  const w = toFiniteNumber(whole);
  if (p === null || w === null || w <= 0) return null;
  return Number(((p / w) * 100).toFixed(digits));
}

export interface ChartPoint {
  x: string;
  y: number | null;
}

/** Keep missing points as null gaps so a chart never draws an invented zero. */
export function toChartSeries(points: ReadonlyArray<{ x: string; y: unknown }>): ChartPoint[] {
  return points.map((p) => ({ x: p.x, y: toFiniteNumber(p.y) }));
}

/** A trend may be shown only when both periods are known and the baseline is positive. */
export function trendPercent(current: unknown, previous: unknown): number | null {
  const c = toFiniteNumber(current);
  const p = toFiniteNumber(previous);
  if (c === null || p === null || p <= 0) return null;
  return Number((((c - p) / p) * 100).toFixed(1));
}
