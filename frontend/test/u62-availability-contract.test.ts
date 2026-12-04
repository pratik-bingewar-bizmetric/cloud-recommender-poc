import test from "node:test";
import assert from "node:assert";
import {
  NULL_LABEL,
  displayText,
  normalizeAvailability,
  ratioPercent,
  resolveMetric,
  sumKnown,
  toChartSeries,
  trendPercent,
} from "../src/lib/availability";
import { rangeOptions, resolveRange } from "../src/lib/dateRanges";
import { filterKey, FILTER_CHANGE_TRIGGERS_PAID_CALLS, DashboardFilters } from "../src/lib/dashboardFilters";
import { RequestGuard } from "../src/lib/requestGuard";

const usd = { kind: "currency" as const };

test("actual numeric value is shown as formatted", () => {
  const r = resolveMetric({ value: "67.956745" });
  assert.strictEqual(r.state, "available");
  assert.strictEqual(displayText(r, usd), "$67.96");
});

test("confirmed zero stays zero and is not NULL", () => {
  const r = resolveMetric({ value: 0, state: "verified_zero" });
  assert.strictEqual(r.value, 0);
  assert.strictEqual(displayText(r, usd), "$0.00");
  assert.strictEqual(displayText(resolveMetric({ value: 0 }), { kind: "percent" }), "0%");
});

test("missing values are NULL, never zero", () => {
  for (const v of [null, undefined, "", NaN, "abc"]) {
    const r = resolveMetric({ value: v });
    assert.strictEqual(r.value, null);
    assert.strictEqual(displayText(r, usd), NULL_LABEL);
  }
});

test("unavailable states hide any value and show NULL with a reason", () => {
  for (const s of ["approval_required", "access_denied", "authentication_required", "compute_unavailable", "unsupported", "provider_error", "network_error", "no_datapoints", "not_queried"]) {
    const r = resolveMetric({ value: 123, state: s });
    assert.strictEqual(r.value, null, s);
    assert.strictEqual(displayText(r, { kind: "number" }), NULL_LABEL, s);
    assert.ok(r.reason.length > 5, s);
  }
});

test("partial and estimated keep the value with a qualifier; stale needs an observation time", () => {
  const partial = resolveMetric({ value: 10, state: "partial_data", coverage: 0.4 });
  assert.strictEqual(partial.value, 10);
  assert.strictEqual(partial.qualified, true);
  assert.strictEqual(partial.coverage, 0.4);
  assert.strictEqual(resolveMetric({ value: 5, state: "estimated" }).qualified, true);
  assert.strictEqual(resolveMetric({ value: 5, state: "stale" }).value, null);
  assert.strictEqual(resolveMetric({ value: 5, state: "stale", observedAt: "2026-12-01T00:00:00Z" }).value, 5);
  assert.strictEqual(resolveMetric({ value: null, state: "partial_data" }).value, null);
});

test("loading is neither NULL nor zero", () => {
  const r = resolveMetric({ value: 0, state: "loading" });
  assert.strictEqual(r.state, "loading");
  assert.strictEqual(displayText(r, usd), null);
});

test("backend source-state aliases map onto the canonical contract", () => {
  assert.strictEqual(normalizeAvailability("permission_denied"), "access_denied");
  assert.strictEqual(normalizeAvailability("PARTIAL"), "partial_data");
  assert.strictEqual(normalizeAvailability("no_data"), "no_data_observed");
  assert.strictEqual(normalizeAvailability("warehouse_unavailable"), "compute_unavailable");
  assert.strictEqual(normalizeAvailability("nonsense"), null);
});

test("aggregations never invent zero", () => {
  assert.strictEqual(sumKnown([null, undefined]), null);
  assert.strictEqual(sumKnown([null, 2, "3"]), 5);
  assert.strictEqual(sumKnown([0, null]), 0);
  assert.strictEqual(ratioPercent(1, 0), null);
  assert.strictEqual(ratioPercent(null, 10), null);
  assert.strictEqual(ratioPercent(1, 4), 25);
  assert.strictEqual(trendPercent(10, null), null);
  assert.strictEqual(trendPercent(10, 0), null);
  assert.strictEqual(trendPercent(110, 100), 10);
});

test("chart series keep missing points as null gaps", () => {
  const s = toChartSeries([{ x: "a", y: 1 }, { x: "b", y: null }, { x: "c", y: "" }, { x: "d", y: 0 }]);
  assert.deepStrictEqual(s.map((p) => p.y), [1, null, null, 0]);
});

test("date ranges: half-open UTC intervals and context-specific options", () => {
  const now = new Date("2026-12-04T10:30:00Z");
  const prev = resolveRange("previous_month", now, "financial")!;
  assert.strictEqual(prev.start, "2026-11-01T00:00:00.000Z");
  assert.strictEqual(prev.end, "2026-12-01T00:00:00.000Z");
  const cur = resolveRange("current_month", now, "financial")!;
  assert.strictEqual(cur.end, "2026-12-05T00:00:00.000Z");
  assert.strictEqual(resolveRange("last_24h", now, "operational")!.granularity, "hourly");
  assert.strictEqual(resolveRange("last_12m", now, "financial")!.granularity, "monthly");
  assert.strictEqual(resolveRange("latest_billing_period", now, "financial"), null);
  const lbp = resolveRange("latest_billing_period", now, "financial", {
    latestBillingPeriod: { start: "2026-09-01T00:00:00Z", end: "2026-10-01T00:00:00Z" },
  })!;
  assert.strictEqual(lbp.start, "2026-09-01T00:00:00.000Z");
  assert.strictEqual(resolveRange("custom", now, "financial"), null);
  assert.strictEqual(resolveRange("custom", now, "financial", { custom: { start: "2026-10-02", end: "2026-10-01" } }), null);
  assert.ok(rangeOptions("financial").some((o) => o.id === "latest_billing_period"));
  assert.ok(!rangeOptions("operational").some((o) => o.id === "latest_billing_period"));
  assert.strictEqual(rangeOptions("inventory").length, 0);
});

const base: DashboardFilters = {
  provider: "aws",
  connectionId: "c1",
  scopeId: "435305479688",
  rangeId: "last_30d",
  start: "2026-11-05T00:00:00.000Z",
  end: "2026-12-05T00:00:00.000Z",
  granularity: "daily",
};

test("filter keys separate provider, connection, scope and interval", () => {
  const k = filterKey(base, "kpi");
  assert.notStrictEqual(k, filterKey({ ...base, provider: "azure" }, "kpi"));
  assert.notStrictEqual(k, filterKey({ ...base, connectionId: "c2" }, "kpi"));
  assert.notStrictEqual(k, filterKey({ ...base, scopeId: "x" }, "kpi"));
  assert.notStrictEqual(k, filterKey({ ...base, end: "2026-12-06T00:00:00.000Z" }, "kpi"));
  assert.strictEqual(k, filterKey({ ...base }, "kpi"));
  assert.strictEqual(FILTER_CHANGE_TRIGGERS_PAID_CALLS, false);
});

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

test("request guard: an older slow response cannot overwrite a newer one", async () => {
  const g = new RequestGuard();
  const slow = g.run("a", async () => {
    await sleep(40);
    return "old";
  });
  const fast = g.run("b", async () => "new");
  const [s, f] = await Promise.all([slow, fast]);
  assert.strictEqual(f.current, true);
  assert.strictEqual(f.data, "new");
  assert.strictEqual(s.current, false);
});

test("request guard: aborts the previous request signal", async () => {
  const g = new RequestGuard();
  let aborted = false;
  const first = g.run("a", (signal) => new Promise<string>((resolve) => {
    signal.addEventListener("abort", () => {
      aborted = true;
      resolve("x");
    });
  }));
  await g.run("b", async () => "y");
  await first;
  assert.strictEqual(aborted, true);
});

test("request guard: identical concurrent requests share one fetch", async () => {
  const g = new RequestGuard();
  let calls = 0;
  const fetcher = async () => {
    calls += 1;
    await sleep(20);
    return 1;
  };
  await Promise.all([g.dedupe("k", fetcher), g.dedupe("k", fetcher), g.dedupe("k", fetcher)]);
  assert.strictEqual(calls, 1);
});

test("request guard: a timeout ends loading with an error state", async () => {
  const g = new RequestGuard();
  const r = await g.run("t", () => new Promise<string>(() => {}), 30);
  assert.strictEqual(r.status, "timeout");
  assert.ok(r.error);
});

test("request guard: failures are reported, not swallowed", async () => {
  const g = new RequestGuard();
  const r = await g.run("e", async () => {
    throw new Error("boom");
  });
  assert.strictEqual(r.status, "error");
  assert.strictEqual(r.error?.message, "boom");
});
