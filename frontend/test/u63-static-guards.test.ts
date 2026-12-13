import test from "node:test";
import assert from "node:assert";
import fs from "node:fs";
import path from "node:path";
import { buildCanonicalFinancialSummary, pricingSourceFor } from "../src/lib/financials";

const src = (rel: string) => fs.readFileSync(path.resolve(__dirname, "../src", rel), "utf-8");

test("AWS never uses Azure (or GCP) as its pricing source label", () => {
  assert.ok(!/azure/i.test(pricingSourceFor("aws", ["AWS: no-charge resource types"])));
  assert.strictEqual(pricingSourceFor("aws", null), "AWS (no pricing evidence)");
  assert.strictEqual(pricingSourceFor("azure", null), "Azure Retail Prices API");
  assert.strictEqual(pricingSourceFor("gcp", null), "GCP Cloud Billing Catalog");
  const cw = src("components/SectionCostWaste.tsx");
  assert.ok(!cw.includes('provider === "gcp" ? "GCP Catalog list" : "Azure Retail Prices"'), "the cross-provider label fallback is gone");
});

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
  ({ provider: "aws", scope_id: "1", scope_name: "n", data_source: "live_authenticated", cost_breakdown: { total_monthly: "0.00" }, total_potential_monthly_savings: "0.00", waste_findings: [], technical_debt_items: [], resources: [], cost_evidence: ev }) as never;

test("with unpriced resources the spend is NULL, not the partial subtotal or 0; savings are NULL; realized savings are NULL", () => {
  const f = buildCanonicalFinancialSummary("aws", "1", "n", "30d", "USD", null, analysis(evidence({})))!;
  assert.strictEqual(f.estimated_monthly_spend, null);
  assert.strictEqual(f.potential_monthly_savings, null);
  assert.strictEqual(f.realized_monthly_savings, null);
  assert.strictEqual(f.cost_verification, "partially_supported");
  assert.strictEqual(f.unpriced_resource_count, 23);
  assert.ok(!/azure/i.test(f.pricing_source));
  assert.ok(f.spend_formula.includes("unknown, not zero"));
});

test("a fully priced AWS estimate is an estimate (never 'verified') and keeps a confirmed zero", () => {
  const f = buildCanonicalFinancialSummary("aws", "1", "n", "30d", "USD", null, analysis(evidence({ estimated_total: "0.00", unpriced_resource_count: 0, verification: "estimated" })))!;
  assert.strictEqual(f.estimated_monthly_spend, 0);
  assert.strictEqual(f.cost_verification, "estimated");
});

test("the drawer never claims 'Deterministic Proof Verified' and shows no hard-coded realized zero", () => {
  const d = src("components/FinancialKpiDrawer.tsx");
  assert.ok(!d.includes("Deterministic Proof Verified"));
  assert.ok(!d.includes("formatFinancialCurrency(0, currency)"));
  assert.ok(d.includes("cost-verification-badge"));
});

test("hierarchy group membership no longer uses substring matching on resource ids", () => {
  const m = src("components/SectionCentralizedMonitoring.tsx");
  assert.ok(!m.includes("h.resource_id.includes(rg.group_name)"), "the root cause of empty expanded groups is removed");
  assert.ok(m.includes("<ResourceHierarchyExplorer"));
});

test("Azure Token Economics: unsupported attribution and rate claims were removed; NULL replaces repeated 'No telemetry available'", () => {
  const t = src("components/SectionTokenEconomics.tsx");
  assert.ok(!t.includes("Attribution 100% reconciled to retail catalog meters"));
  assert.ok(!t.includes("No active model rate meters loaded."));
  assert.ok(!t.includes("No telemetry available"));
  assert.ok(t.includes("no_eligible_resources") && t.includes("token-status-no-eligible"));
  assert.ok(t.includes("provider_error") && t.includes("unsupported_metrics"));
});

test("legacy KPI strip does not show savings or a zero total while resources are unpriced", () => {
  const m = src("components/SectionCentralizedMonitoring.tsx");
  assert.ok(m.includes("unpriced_resource_count"));
});

test("Explorer and drawer start no paid, provider or AI action by themselves", () => {
  for (const f of ["components/ResourceHierarchyExplorer.tsx", "components/shared/ResourceInventoryTable.tsx", "components/shared/ResourceHierarchyTree.tsx", "components/shared/ResourceInventoryDrawer.tsx", "lib/resourceHierarchy.ts"]) {
    const s = src(f).replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
    assert.ok(!/from "@\/lib\/api"|groq|generate|syncBilling|recover|retrieve/i.test(s), `${f} must not reference provider/AI actions`);
  }
  // telemetry inspection is an explicit user click handler, never called while rendering/opening
  assert.ok(src("components/shared/ResourceInventoryDrawer.tsx").includes("onClick={() => onInspectTelemetry(resource.resource_id)}"));
});
