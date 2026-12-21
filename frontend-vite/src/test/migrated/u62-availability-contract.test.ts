import { describe, it, expect } from "vitest";
import {
  NULL_LABEL,
  displayText,
  normalizeAvailability,
  ratioPercent,
  resolveMetric,
  sumKnown,
  toChartSeries,
  trendPercent,
} from "../../lib/availability";
import { rangeOptions, resolveRange } from "../../lib/dateRanges";
import {
  filterKey,
  FILTER_CHANGE_TRIGGERS_PAID_CALLS,
  type DashboardFilters,
} from "../../lib/dashboardFilters";
import { RequestGuard } from "../../lib/requestGuard";

const usd = { kind: "currency" as const };

const base: DashboardFilters = {
  provider: "aws",
  connectionId: "c1",
  scopeId: "435305479688",
  rangeId: "last_30d",
  start: "2026-11-05T00:00:00.000Z",
  end: "2026-12-05T00:00:00.000Z",
  granularity: "daily",
};

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

describe("U6.2 Availability Contract, Date Ranges & RequestGuard", () => {
  it("actual numeric value is shown as formatted", () => {
    const r = resolveMetric({ value: "67.956745" });
    expect(r.state).toBe("available");
    expect(displayText(r, usd)).toBe("$67.96");
  });

  it("confirmed zero stays zero and is not NULL", () => {
    const r = resolveMetric({ value: 0, state: "verified_zero" });
    expect(r.value).toBe(0);
    expect(displayText(r, usd)).toBe("$0.00");
    expect(displayText(resolveMetric({ value: 0 }), { kind: "percent" })).toBe("0%");
  });

  it("missing values are NULL, never zero", () => {
    for (const v of [null, undefined, "", NaN, "abc"]) {
      const r = resolveMetric({ value: v });
      expect(r.value).toBeNull();
      expect(displayText(r, usd)).toBe(NULL_LABEL);
    }
  });

  it("unavailable states hide any value and show NULL with a reason", () => {
    for (const s of [
      "approval_required",
      "access_denied",
      "authentication_required",
      "compute_unavailable",
      "unsupported",
      "provider_error",
      "network_error",
      "no_datapoints",
      "not_queried",
    ]) {
      const r = resolveMetric({ value: 123, state: s });
      expect(r.value, s).toBeNull();
      expect(displayText(r, { kind: "number" }), s).toBe(NULL_LABEL);
      expect(r.reason.length, s).toBeGreaterThan(5);
    }
  });

  it("partial and estimated keep the value with a qualifier; stale needs an observation time", () => {
    const partial = resolveMetric({ value: 10, state: "partial_data", coverage: 0.4 });
    expect(partial.value).toBe(10);
    expect(partial.qualified).toBe(true);
    expect(partial.coverage).toBe(0.4);
    expect(resolveMetric({ value: 5, state: "estimated" }).qualified).toBe(true);
    expect(resolveMetric({ value: 5, state: "stale" }).value).toBeNull();
    expect(
      resolveMetric({ value: 5, state: "stale", observedAt: "2026-12-01T00:00:00Z" }).value
    ).toBe(5);
    expect(resolveMetric({ value: null, state: "partial_data" }).value).toBeNull();
  });

  it("loading is neither NULL nor zero", () => {
    const r = resolveMetric({ value: 0, state: "loading" });
    expect(r.state).toBe("loading");
    expect(displayText(r, usd)).toBeNull();
  });

  it("backend source-state aliases map onto the canonical contract", () => {
    expect(normalizeAvailability("permission_denied")).toBe("access_denied");
    expect(normalizeAvailability("PARTIAL")).toBe("partial_data");
    expect(normalizeAvailability("no_data")).toBe("no_data_observed");
    expect(normalizeAvailability("warehouse_unavailable")).toBe("compute_unavailable");
    expect(normalizeAvailability("nonsense")).toBeNull();
  });

  it("aggregations never invent zero", () => {
    expect(sumKnown([null, undefined])).toBeNull();
    expect(sumKnown([null, 2, "3"])).toBe(5);
    expect(sumKnown([0, null])).toBe(0);
    expect(ratioPercent(1, 0)).toBeNull();
    expect(ratioPercent(null, 10)).toBeNull();
    expect(ratioPercent(1, 4)).toBe(25);
    expect(trendPercent(10, null)).toBeNull();
    expect(trendPercent(10, 0)).toBeNull();
    expect(trendPercent(110, 100)).toBe(10);
  });

  it("chart series keep missing points as null gaps", () => {
    const s = toChartSeries([
      { x: "a", y: 1 },
      { x: "b", y: null },
      { x: "c", y: "" },
      { x: "d", y: 0 },
    ]);
    expect(s.map((p) => p.y)).toEqual([1, null, null, 0]);
  });

  it("date ranges: half-open UTC intervals and context-specific options", () => {
    const now = new Date("2026-12-04T10:30:00Z");
    const prev = resolveRange("previous_month", now, "financial")!;
    expect(prev.start).toBe("2026-11-01T00:00:00.000Z");
    expect(prev.end).toBe("2026-12-01T00:00:00.000Z");
    const cur = resolveRange("current_month", now, "financial")!;
    expect(cur.end).toBe("2026-12-05T00:00:00.000Z");
    expect(resolveRange("last_24h", now, "operational")!.granularity).toBe("hourly");
    expect(resolveRange("last_12m", now, "financial")!.granularity).toBe("monthly");
    expect(resolveRange("latest_billing_period", now, "financial")).toBeNull();
    const lbp = resolveRange("latest_billing_period", now, "financial", {
      latestBillingPeriod: { start: "2026-09-01T00:00:00Z", end: "2026-10-01T00:00:00Z" },
    })!;
    expect(lbp.start).toBe("2026-09-01T00:00:00.000Z");
    expect(resolveRange("custom", now, "financial")).toBeNull();
    expect(
      resolveRange("custom", now, "financial", {
        custom: { start: "2026-10-02", end: "2026-10-01" },
      })
    ).toBeNull();
    expect(rangeOptions("financial").some((o) => o.id === "latest_billing_period")).toBe(true);
    expect(rangeOptions("operational").some((o) => o.id === "latest_billing_period")).toBe(false);
    expect(rangeOptions("inventory").length).toBe(0);
  });

  it("filter keys separate provider, connection, scope and interval", () => {
    const k = filterKey(base, "kpi");
    expect(k).not.toBe(filterKey({ ...base, provider: "azure" }, "kpi"));
    expect(k).not.toBe(filterKey({ ...base, connectionId: "c2" }, "kpi"));
    expect(k).not.toBe(filterKey({ ...base, scopeId: "x" }, "kpi"));
    expect(k).not.toBe(filterKey({ ...base, end: "2026-12-06T00:00:00.000Z" }, "kpi"));
    expect(k).toBe(filterKey({ ...base }, "kpi"));
    expect(FILTER_CHANGE_TRIGGERS_PAID_CALLS).toBe(false);
  });

  it("request guard: an older slow response cannot overwrite a newer one", async () => {
    const g = new RequestGuard();
    const slow = g.run("a", async () => {
      await sleep(40);
      return "old";
    });
    const fast = g.run("b", async () => "new");
    const [s, f] = await Promise.all([slow, fast]);
    expect(f.current).toBe(true);
    expect(f.data).toBe("new");
    expect(s.current).toBe(false);
  });

  it("request guard: aborts the previous request signal", async () => {
    const g = new RequestGuard();
    let aborted = false;
    const first = g.run(
      "a",
      (signal) =>
        new Promise<string>((resolve) => {
          signal.addEventListener("abort", () => {
            aborted = true;
            resolve("x");
          });
        })
    );
    await g.run("b", async () => "y");
    await first;
    expect(aborted).toBe(true);
  });

  it("request guard: identical concurrent requests share one fetch", async () => {
    const g = new RequestGuard();
    let calls = 0;
    const fetcher = async () => {
      calls += 1;
      await sleep(20);
      return 1;
    };
    await Promise.all([g.dedupe("k", fetcher), g.dedupe("k", fetcher), g.dedupe("k", fetcher)]);
    expect(calls).toBe(1);
  });

  it("request guard: a timeout ends loading with an error state", async () => {
    const g = new RequestGuard();
    const r = await g.run("t", () => new Promise<string>(() => {}), 30);
    expect(r.status).toBe("timeout");
    expect(r.error).toBeTruthy();
  });

  it("request guard: failures are reported, not swallowed", async () => {
    const g = new RequestGuard();
    const r = await g.run("e", async () => {
      throw new Error("boom");
    });
    expect(r.status).toBe("error");
    expect(r.error?.message).toBe("boom");
  });
});
