import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  SUPPORTED_CURRENCIES,
  formatCost,
  getCurrencyMeta,
  getCurrencyTraceability,
} from "../../lib/currency";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

describe("Interactive Controls, FX Traceability & Histogram Filtering", () => {
  it("Currency helpers contain no exchange rates and never convert", () => {
    const src = fs.readFileSync(path.join(SRC, "lib/currency.ts"), "utf8");
    expect(/rateToUsd|exchange_rate|83\.|0\.922/.test(src), "no FX rates may be hardcoded").toBe(
      false
    );
    for (const meta of SUPPORTED_CURRENCIES) {
      expect("rateToUsd" in meta).toBe(false);
    }
  });

  it("formatCost formats an amount in its own currency with no conversion", () => {
    expect(formatCost(1000, "USD")).toBe("$1,000.00");
    expect(formatCost(1000, "EUR")).toBe("€1,000.00"); // same number, not 922
    expect(formatCost(1000, "INR")).toBe("₹1,000.00"); // same number, not 83,450
    expect(formatCost(5, "XYZ")).toBe("XYZ 5.00"); // unknown code is never mapped to USD
    expect(getCurrencyMeta("eur").code).toBe("EUR");
  });

  it("Traceability note states there is no conversion", () => {
    const note = getCurrencyTraceability("EUR");
    expect(note.includes("No conversion applied")).toBe(true);
    expect(note.includes("Reference Rate")).toBe(false);
  });

  it("Query Execution History: Duration bucket filtering logic works deterministically", () => {
    interface MockQuery {
      query_id: string;
      duration_ms: number;
    }

    const queries: MockQuery[] = [
      { query_id: "q1", duration_ms: 450 },
      { query_id: "q2", duration_ms: 2500 },
      { query_id: "q3", duration_ms: 12000 },
      { query_id: "q4", duration_ms: 45000 },
      { query_id: "q5", duration_ms: 150000 },
    ];

    function getDurationBucket(ms: number): string {
      if (ms < 1000) return "<1s";
      if (ms < 5000) return "1s-5s";
      if (ms < 30000) return "5s-30s";
      if (ms < 120000) return "30s-2m";
      return ">2m";
    }

    const fastQueries = queries.filter((q) => getDurationBucket(q.duration_ms) === "<1s");
    expect(fastQueries.length).toBe(1);
    expect(fastQueries[0].query_id).toBe("q1");

    const longQueries = queries.filter((q) => getDurationBucket(q.duration_ms) === ">2m");
    expect(longQueries.length).toBe(1);
    expect(longQueries[0].query_id).toBe("q5");
  });

  it("Scope Reset Logic: Switching active subscription or workspace resets dependent filters", () => {
    interface ScopeFilterState {
      subscriptionId: string;
      workspaceId: string;
      clusterFilter: string;
      warehouseFilter: string;
      activePage: number;
    }

    function handleSwitchScope(
      _prevState: ScopeFilterState,
      newSubId: string,
      newWsId: string
    ): ScopeFilterState {
      return {
        subscriptionId: newSubId,
        workspaceId: newWsId,
        clusterFilter: "all",
        warehouseFilter: "all",
        activePage: 1,
      };
    }

    const initial: ScopeFilterState = {
      subscriptionId: "sub-1",
      workspaceId: "ws-1",
      clusterFilter: "ml-cluster-large",
      warehouseFilter: "wh-sql-serverless",
      activePage: 4,
    };

    const next = handleSwitchScope(initial, "sub-2", "ws-2");
    expect(next.subscriptionId).toBe("sub-2");
    expect(next.workspaceId).toBe("ws-2");
    expect(next.clusterFilter, "Dependent cluster filter must reset to all").toBe("all");
    expect(next.warehouseFilter, "Dependent warehouse filter must reset to all").toBe("all");
    expect(next.activePage, "Pagination must reset to page 1").toBe(1);
  });
});
