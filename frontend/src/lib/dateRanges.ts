/**
 * Date-range contract (U6.2). All instants are UTC. Intervals are half-open: [start, end).
 * Financial and operational pages offer different options; inventory is a snapshot and has none.
 */
export type RangeId =
  | "last_1h"
  | "last_24h"
  | "last_7d"
  | "last_30d"
  | "last_90d"
  | "current_month"
  | "previous_month"
  | "last_12m"
  | "latest_billing_period"
  | "custom";

export type DateContext = "financial" | "operational" | "inventory";
export type Granularity = "hourly" | "daily" | "monthly";

export interface RangeOption {
  id: RangeId;
  label: string;
}

const LABELS: Record<RangeId, string> = {
  last_1h: "Last 1 hour",
  last_24h: "Last 24 hours",
  last_7d: "Last 7 days",
  last_30d: "Last 30 days",
  last_90d: "Last 90 days",
  current_month: "Current month",
  previous_month: "Previous month",
  last_12m: "Last 12 months",
  latest_billing_period: "Latest available billing period",
  custom: "Custom range",
};

const BY_CONTEXT: Record<DateContext, RangeId[]> = {
  financial: ["latest_billing_period", "current_month", "previous_month", "last_30d", "last_90d", "last_12m", "custom"],
  operational: ["last_1h", "last_24h", "last_7d", "last_30d", "last_90d", "custom"],
  inventory: [],
};

export function rangeOptions(context: DateContext): RangeOption[] {
  return BY_CONTEXT[context].map((id) => ({ id, label: LABELS[id] }));
}

export interface ResolvedRange {
  id: RangeId;
  /** Inclusive UTC start. */
  start: string;
  /** Exclusive UTC end. */
  end: string;
  granularity: Granularity;
  label: string;
}

export interface BillingPeriod {
  start: string;
  end: string;
}

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const utcDay = (d: Date) => Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
const iso = (ms: number) => new Date(ms).toISOString();

function granularityFor(ms: number, context: DateContext): Granularity {
  if (context === "operational") return ms <= 2 * DAY ? "hourly" : "daily";
  return ms > 120 * DAY ? "monthly" : "daily";
}

/**
 * Resolve a range id into concrete UTC bounds. Returns null for options that need extra input
 * (custom without bounds, latest_billing_period without a known period) so callers show NULL, not a guess.
 */
export function resolveRange(
  id: RangeId,
  now: Date,
  context: DateContext,
  opts: { custom?: { start: string; end: string } | null; latestBillingPeriod?: BillingPeriod | null } = {}
): ResolvedRange | null {
  const nowMs = now.getTime();
  const mk = (start: number, end: number): ResolvedRange => ({
    id,
    start: iso(start),
    end: iso(end),
    granularity: granularityFor(end - start, context),
    label: LABELS[id],
  });
  switch (id) {
    case "last_1h":
      return mk(nowMs - HOUR, nowMs);
    case "last_24h":
      return mk(nowMs - DAY, nowMs);
    case "last_7d":
      return mk(utcDay(now) - 6 * DAY, utcDay(now) + DAY);
    case "last_30d":
      return mk(utcDay(now) - 29 * DAY, utcDay(now) + DAY);
    case "last_90d":
      return mk(utcDay(now) - 89 * DAY, utcDay(now) + DAY);
    case "current_month":
      return mk(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1), utcDay(now) + DAY);
    case "previous_month":
      return mk(
        Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 1, 1),
        Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1)
      );
    case "last_12m":
      return mk(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 11, 1), utcDay(now) + DAY);
    case "latest_billing_period": {
      const p = opts.latestBillingPeriod;
      if (!p) return null;
      const s = Date.parse(p.start);
      const e = Date.parse(p.end);
      return Number.isFinite(s) && Number.isFinite(e) && e > s ? mk(s, e) : null;
    }
    case "custom": {
      const c = opts.custom;
      if (!c) return null;
      const s = Date.parse(c.start);
      const e = Date.parse(c.end);
      return Number.isFinite(s) && Number.isFinite(e) && e > s ? mk(s, e) : null;
    }
  }
}
