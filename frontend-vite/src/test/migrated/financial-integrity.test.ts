import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  FINANCIAL_UNAVAILABLE_MESSAGES,
  NO_DATA_LABEL,
  buildCanonicalFinancialSummary,
  financialErrorFromStatus,
  financialUnavailableReason,
  formatFinancialCurrency,
  isFixtureDataSource,
  percentOf,
  periodSuffix,
  toFiniteNumber,
} from "../../lib/financials";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

function walk(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) {
      if (e.name === "test") continue;
      walk(p, out);
    } else if (/\.(ts|tsx)$/.test(e.name)) {
      out.push(p);
    }
  }
  return out;
}

const HARDCODED = ["225.11", "118.27", "280.87", "84.27", "105.21", "91.25", "52.5%"];

const analysis = (over: Record<string, unknown> = {}) =>
  ({
    data_source: "live_authenticated",
    cost_breakdown: null,
    total_potential_monthly_savings: null,
    waste_findings: [],
    resources: [],
    ...over,
  }) as never;

describe("Financial Integrity", () => {
  it("none of the known hardcoded financial figures remain in frontend source", () => {
    const offenders: string[] = [];
    for (const file of walk(SRC)) {
      const text = fs.readFileSync(file, "utf-8");
      for (const v of HARDCODED) {
        if (text.includes(v)) offenders.push(`${path.relative(SRC, file)}: ${v}`);
      }
    }
    expect(offenders).toEqual([]);
  });

  it("reference/fixture financial generators and fake scope names are removed", () => {
    const lib = fs.readFileSync(path.join(SRC, "lib/financials.ts"), "utf-8");
    expect(lib.includes("getAzureReferenceFinancials")).toBe(false);
    expect(lib.includes("getGcpReferenceFinancials")).toBe(false);
    for (const file of walk(path.join(SRC, "components"))) {
      const text = fs.readFileSync(file, "utf-8");
      expect(text.includes("sub-prod-enterprise-01"), `${file} references the fake scope`).toBe(
        false
      );
      expect(
        text.includes("Production Enterprise Subscription"),
        `${file} uses a fake scope name`
      ).toBe(false);
    }
  });

  it("Dashboard no longer invents a trend from fixed multipliers or a synthetic budget", () => {
    const text = fs.readFileSync(path.join(SRC, "components/DashboardView.tsx"), "utf-8");
    expect(text.includes("0.76, 0.84")).toBe(false);
    expect(text.includes("base * 1.05")).toBe(false);
  });

  it("null, undefined and non-finite amounts render 'No data available', never $0.00", () => {
    for (const v of [null, undefined, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(formatFinancialCurrency(v)).toBe(NO_DATA_LABEL);
    }
    expect(NO_DATA_LABEL).toBe("No data available");
  });

  it("a confirmed real zero and real values still format normally", () => {
    expect(formatFinancialCurrency(0)).toBe("$0.00");
    expect(formatFinancialCurrency(12.5)).toBe("$12.50");
    expect(formatFinancialCurrency(1000)).toBe("$1,000.00");
  });

  it("toFiniteNumber keeps null/empty/NaN as null and parses real strings", () => {
    expect(toFiniteNumber(null)).toBeNull();
    expect(toFiniteNumber(undefined)).toBeNull();
    expect(toFiniteNumber("")).toBeNull();
    expect(toFiniteNumber("abc")).toBeNull();
    expect(toFiniteNumber("12.50")).toBe(12.5);
    expect(toFiniteNumber(0)).toBe(0);
    expect(percentOf(null, 10)).toBeNull();
    expect(percentOf(5, 0)).toBeNull();
    expect(percentOf(5, 20)).toBe(25);
  });

  it("no source data returns null for every provider (no reference summary)", () => {
    expect(buildCanonicalFinancialSummary("azure", "", "")).toBeNull();
    expect(buildCanonicalFinancialSummary("gcp", "", "")).toBeNull();
    expect(financialUnavailableReason(null, null, null)).toBe("NO_DATA");
  });

  it("fixture-labelled payloads are never shown as live financials", () => {
    for (const src of ["mock_fixture", "simulation_fixture", "ai_proposed"]) {
      expect(isFixtureDataSource(src)).toBe(true);
      const a = analysis({
        data_source: src,
        cost_breakdown: { total_monthly: "999.99" },
        total_potential_monthly_savings: "111.11",
      });
      expect(buildCanonicalFinancialSummary("azure", "s", "n", "30d", "USD", null, a)).toBeNull();
      expect(financialUnavailableReason(null, a)).toBe("FIXTURE_DATA");
    }
    const overview = {
      data_source: "mock_fixture",
      kpis: { estimated_monthly_cost: "50.00" },
    } as never;
    expect(buildCanonicalFinancialSummary("azure", "s", "n", "30d", "USD", overview)).toBeNull();
    expect(FINANCIAL_UNAVAILABLE_MESSAGES.FIXTURE_DATA).toMatch(/Authentication required/);
  });

  it("null source values stay null: no fallback constant, no zero, no invented category split", () => {
    const s = buildCanonicalFinancialSummary("azure", "sub-1", "Sub 1", "30d", "USD", null, analysis());
    expect(s).toBeTruthy();
    expect(s!.estimated_monthly_spend).toBeNull();
    expect(s!.potential_monthly_savings).toBeNull();
    expect(s!.projected_annual_savings).toBeNull();
    expect(s!.savings_percentage_of_spend).toBeNull();
    expect(s!.categories).toEqual([]);
    expect(s!.findings).toEqual([]);
    expect(s!.included_resources_count).toBe(0);
    expect(s!.actual_billed_monthly_spend).toBeNull();
  });

  it("empty billing response (no breakdown, overview without cost) yields null spend", () => {
    const overview = {
      data_source: "live_authenticated",
      kpis: {
        estimated_monthly_cost: null,
        potential_monthly_savings: null,
        total_resources: undefined,
      },
    } as never;
    const s = buildCanonicalFinancialSummary("azure", "s", "n", "30d", "USD", overview, null);
    expect(s).toBeTruthy();
    expect(s!.estimated_monthly_spend).toBeNull();
    expect(s!.included_resources_count).toBeNull();
    expect(FINANCIAL_UNAVAILABLE_MESSAGES.NO_BILLING_DATA).toBe("No billing data available.");
  });

  it("real source data renders actual values and only the provider's own categories", () => {
    const a = analysis({
      cost_breakdown: { total_monthly: "100.00", compute: "60.00", storage: "40.00", database: null },
      total_potential_monthly_savings: "25.00",
    });
    const s = buildCanonicalFinancialSummary("azure", "sub-1", "Sub 1", "30d", "USD", null, a);
    expect(s).toBeTruthy();
    expect(s!.estimated_monthly_spend).toBe(100);
    expect(s!.potential_monthly_savings).toBe(25);
    expect(s!.projected_annual_savings).toBe(300);
    expect(s!.savings_percentage_of_spend).toBe(25);
    expect(s!.categories.map((c) => [c.name, c.amount_usd, c.percentage_of_total])).toEqual([
      ["Compute", 60, 60],
      ["Storage", 40, 40],
    ]);
    expect(s!.spend_basis).toBe("estimated_public_list");
    expect(
      s!.actual_billed_monthly_spend,
      "estimates are never presented as actual billing"
    ).toBeNull();
    expect(s!.scope_id).toBe("sub-1");
  });

  it("Azure and GCP figures are never mixed", () => {
    const a = analysis({ cost_breakdown: { total_monthly: "10.00" } });
    const az = buildCanonicalFinancialSummary("azure", "s", "n", "30d", "USD", null, a);
    const gcp = buildCanonicalFinancialSummary("gcp", "p", "n", "30d", "USD", null, a);
    expect(az && gcp).toBeTruthy();
    expect(az!.pricing_source).toBe("Azure Retail Prices API");
    expect(gcp!.pricing_source).toBe("GCP Cloud Billing Catalog");
    expect(az!.estimated_monthly_spend).toBe(10);
    expect(gcp!.estimated_monthly_spend).toBe(10);
    expect(buildCanonicalFinancialSummary("gcp", "", "")).toBeNull();
  });

  it("unavailable-state messages cover auth, no billing, forecast and API error", () => {
    expect(FINANCIAL_UNAVAILABLE_MESSAGES.AUTHENTICATION_REQUIRED).toMatch(
      /Authentication required/
    );
    expect(FINANCIAL_UNAVAILABLE_MESSAGES.FORECAST_UNAVAILABLE).toBe("Forecast unavailable.");
    expect(FINANCIAL_UNAVAILABLE_MESSAGES.API_ERROR).toMatch(/API error/);
    expect(FINANCIAL_UNAVAILABLE_MESSAGES.NO_DATA).toBe(NO_DATA_LABEL);
  });

  it("greenfield simulation stays labelled as a simulation, never as actual spend", () => {
    const cost = {
      total_monthly: "200.00",
      compute: "100.00",
      database: "50.00",
      storage: "30.00",
      ai: "10.00",
      networking: "5.00",
      other: "5.00",
      unpriced_component_count: 0,
    } as never;
    const s = buildCanonicalFinancialSummary("azure", "", "", "30d", "USD", null, null, cost);
    expect(s).toBeTruthy();
    expect(s!.data_provenance).toBe("simulation_benchmark");
    expect(s!.actual_billed_monthly_spend).toBeNull();
    expect(s!.estimated_monthly_spend).toBe(200);
    expect(
      buildCanonicalFinancialSummary("azure", "", "", "30d", "USD", null, null, {
        total_monthly: null,
      } as never)
    ).toBeNull();
  });

  it("HTTP 401 maps to the authentication-required message", () => {
    const e = financialErrorFromStatus(401, "azure");
    expect(e.reason).toBe("AUTHENTICATION_REQUIRED");
    expect(e.message).toBe("Authentication required — run az login.");
    expect(financialErrorFromStatus(401, "gcp").message).toMatch(/gcloud auth login/);
  });

  it("HTTP 403 maps to the access-denied message", () => {
    const e = financialErrorFromStatus(403, "azure");
    expect(e.reason).toBe("ACCESS_DENIED");
    expect(e.message).toBe("Access denied — check your Azure permissions.");
    expect(financialErrorFromStatus(403, "gcp").message).toMatch(/GCP permissions/);
  });

  it("other failures give a generic error state with only the status code", () => {
    for (const status of [400, 404, 500, 502, 503]) {
      const e = financialErrorFromStatus(status, "azure");
      expect(e.reason).toBe("API_ERROR");
      expect(e.message.includes(`HTTP ${status}`)).toBe(true);
    }
    for (const status of [null, undefined, 0]) {
      const e = financialErrorFromStatus(status, "azure");
      expect(e.reason).toBe("API_ERROR");
      expect(e.message).toMatch(/network error/);
    }
  });

  it("error messages never contain tokens, bearer strings or stack traces", () => {
    for (const status of [401, 403, 500, null]) {
      for (const provider of ["azure", "gcp"] as const) {
        const m = financialErrorFromStatus(status, provider).message;
        expect(/bearer|token|secret|traceback|at \w+\.|\n/i.test(m), m).toBe(false);
      }
    }
  });

  it("empty successful response reads 'No billing data available.'", () => {
    expect(FINANCIAL_UNAVAILABLE_MESSAGES.NO_BILLING_DATA).toBe("No billing data available.");
  });

  it("Monitoring keeps only the HTTP status of a failed analysis call and passes it to Cost & Waste", () => {
    const text = fs.readFileSync(
      path.join(SRC, "components/SectionCentralizedMonitoring.tsx"),
      "utf-8"
    );
    expect(
      text.includes("setAnalysisError({ status: err instanceof ApiError ? err.status : null })")
    ).toBe(true);
    expect(text.includes("analysisError={analysisError}")).toBe(true);
    const waste = fs.readFileSync(path.join(SRC, "components/SectionCostWaste.tsx"), "utf-8");
    expect(waste.includes("financialErrorFromStatus(analysisError.status, provider)")).toBe(true);
    expect(waste.includes("analysisError.message"), "raw error text must not be rendered").toBe(
      false
    );
  });

  it("period suffix is dropped when the value is unavailable and kept for real values", () => {
    for (const v of [null, undefined, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(periodSuffix(v, "/mo")).toBe("");
      expect(periodSuffix(v, "/yr")).toBe("");
    }
    expect(periodSuffix(12.5, "/mo")).toBe("/mo");
    expect(periodSuffix(300, "/yr")).toBe("/yr");
  });

  it("a legitimate zero keeps both its $0.00 formatting and its suffix", () => {
    expect(formatFinancialCurrency(0)).toBe("$0.00");
    expect(periodSuffix(0, "/mo")).toBe("/mo");
  });

  it("financial cards render suffixes through periodSuffix, never as bare literals next to a value", () => {
    const files = ["DashboardView", "SectionCostWaste", "FinancialKpiDrawer"];
    for (const f of files) {
      const text = fs.readFileSync(path.join(SRC, `components/${f}.tsx`), "utf-8");
      expect(text.includes("periodSuffix("), `${f} must use periodSuffix`).toBe(true);
      const withoutGuarded = text.replace(
        /savingsAmount === null\s*\? `Savings: \$\{NO_DATA_LABEL\}`\s*: `Save up to \$\{formatFinancialCurrency\([^)]*\)\}\/mo[^`]*`/,
        ""
      );
      expect(
        /formatFinancialCurrency\([^)]*\)\}\/mo/.test(withoutGuarded),
        `${f} has a bare /mo after a formatted value`
      ).toBe(false);
    }
  });

  it("Cost & Waste never claims zero findings or zero opportunities when the analysis did not return", () => {
    const waste = fs.readFileSync(path.join(SRC, "components/SectionCostWaste.tsx"), "utf-8");
    expect(waste.includes("const analysisAvailable = analysisData !== null;")).toBe(true);
    expect(/analysisAvailable\s*\?\s*"Zero unattached disks/.test(waste)).toBe(true);
    expect(
      waste.includes("analysisAvailable ? rawFindings.length + techDebtItems.length : NO_DATA_LABEL")
    ).toBe(true);
  });
});
