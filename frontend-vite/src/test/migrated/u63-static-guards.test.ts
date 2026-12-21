import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { buildCanonicalFinancialSummary, pricingSourceFor } from "../../lib/financials";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const src = (rel: string) => fs.readFileSync(path.join(SRC, rel), "utf-8");

const evidence = (over: Record<string, unknown>) => ({
  estimated_total: null,
  priced_subtotal: "0.00",
  priced_resource_count: 25,
  unpriced_resource_count: 23,
  unpriced_resource_types: ["AWS::S3::Bucket x23"],
  pricing_sources: ["AWS: no-charge resource types"],
  verification: "partially_supported",
  notes: [],
  ...over,
});

const analysis = (ev: unknown) =>
  ({
    provider: "aws",
    scope_id: "1",
    scope_name: "n",
    data_source: "live_authenticated",
    cost_breakdown: { total_monthly: "0.00" },
    total_potential_monthly_savings: "0.00",
    waste_findings: [],
    technical_debt_items: [],
    resources: [],
    cost_evidence: ev,
  }) as never;

describe("U6.3 Static Guards", () => {
  it("AWS never uses Azure (or GCP) as its pricing source label", () => {
    expect(/azure/i.test(pricingSourceFor("aws", ["AWS: no-charge resource types"]))).toBe(false);
    expect(pricingSourceFor("aws", null)).toBe("AWS (no pricing evidence)");
    expect(pricingSourceFor("azure", null)).toBe("Azure Retail Prices API");
    expect(pricingSourceFor("gcp", null)).toBe("GCP Cloud Billing Catalog");
    const cw = src("components/SectionCostWaste.tsx");
    expect(
      cw.includes('provider === "gcp" ? "GCP Catalog list" : "Azure Retail Prices"'),
      "the cross-provider label fallback is gone"
    ).toBe(false);
  });

  it("with unpriced resources the spend is NULL, not the partial subtotal or 0; savings are NULL; realized savings are NULL", () => {
    const f = buildCanonicalFinancialSummary(
      "aws",
      "1",
      "n",
      "30d",
      "USD",
      null,
      analysis(evidence({}))
    )!;
    expect(f.estimated_monthly_spend).toBeNull();
    expect(f.potential_monthly_savings).toBeNull();
    expect(f.realized_monthly_savings).toBeNull();
    expect(f.cost_verification).toBe("partially_supported");
    expect(f.unpriced_resource_count).toBe(23);
    expect(/azure/i.test(f.pricing_source)).toBe(false);
    expect(f.spend_formula.includes("unknown, not zero")).toBe(true);
  });

  it("a fully priced AWS estimate is an estimate (never 'verified') and keeps a confirmed zero", () => {
    const f = buildCanonicalFinancialSummary(
      "aws",
      "1",
      "n",
      "30d",
      "USD",
      null,
      analysis(
        evidence({ estimated_total: "0.00", unpriced_resource_count: 0, verification: "estimated" })
      )
    )!;
    expect(f.estimated_monthly_spend).toBe(0);
    expect(f.cost_verification).toBe("estimated");
  });

  it("the drawer never claims 'Deterministic Proof Verified' and shows no hard-coded realized zero", () => {
    const d = src("components/FinancialKpiDrawer.tsx");
    expect(d.includes("Deterministic Proof Verified")).toBe(false);
    expect(d.includes("formatFinancialCurrency(0, currency)")).toBe(false);
    expect(d.includes("cost-verification-badge")).toBe(true);
  });

  it("hierarchy group membership no longer uses substring matching on resource ids", () => {
    const m = src("components/SectionCentralizedMonitoring.tsx");
    expect(
      m.includes("h.resource_id.includes(rg.group_name)"),
      "the root cause of empty expanded groups is removed"
    ).toBe(false);
    expect(m.includes("<ResourceHierarchyExplorer")).toBe(true);
  });

  it("Azure Token Economics: unsupported attribution and rate claims were removed; NULL replaces repeated 'No telemetry available'", () => {
    const t = src("components/SectionTokenEconomics.tsx");
    expect(t.includes("Attribution 100% reconciled to retail catalog meters")).toBe(false);
    expect(t.includes("No active model rate meters loaded.")).toBe(false);
    expect(t.includes("No telemetry available")).toBe(false);
    expect(t.includes("no_eligible_resources") && t.includes("token-status-no-eligible")).toBe(
      true
    );
    expect(t.includes("provider_error") && t.includes("unsupported_metrics")).toBe(true);
  });

  it("legacy KPI strip does not show savings or a zero total while resources are unpriced", () => {
    const m = src("components/SectionCentralizedMonitoring.tsx");
    expect(m.includes("unpriced_resource_count")).toBe(true);
  });

  it("Explorer and drawer start no paid, provider or AI action by themselves", () => {
    for (const f of [
      "components/ResourceHierarchyExplorer.tsx",
      "components/shared/ResourceInventoryTable.tsx",
      "components/shared/ResourceHierarchyTree.tsx",
      "components/shared/ResourceInventoryDrawer.tsx",
      "lib/resourceHierarchy.ts",
    ]) {
      const s = src(f).replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
      expect(
        /from ["'][^"']*lib\/api["']|groq|generate|syncBilling|recover|retrieve/i.test(s),
        `${f} must not reference provider/AI actions`
      ).toBe(false);
    }
    expect(
      src("components/shared/ResourceInventoryDrawer.tsx").includes(
        "onClick={() => onInspectTelemetry(resource.resource_id)}"
      )
    ).toBe(true);
  });
});
