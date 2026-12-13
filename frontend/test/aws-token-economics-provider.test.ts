import test from "node:test";
import assert from "node:assert";
import fs from "node:fs";
import path from "node:path";

const read = (rel: string) => fs.readFileSync(path.resolve(__dirname, rel), "utf-8");
const section = read("../src/components/SectionTokenEconomics.tsx");
const panel = read("../src/components/monitoring/AwsAiTokenFinopsPanel.tsx");
const api = read("../src/lib/api.ts");

test("AWS routes to exactly one dedicated Token Economics experience", () => {
  assert.strictEqual((section.match(/<AwsAiTokenFinopsPanel/g) ?? []).length, 1);
  const router = section.slice(section.indexOf("export const SectionTokenEconomics"));
  assert.ok(router.includes('props.provider === "aws"'), "provider router must branch on aws");
  assert.ok(router.indexOf("<AwsAiTokenFinopsPanel") < router.indexOf("<GenericTokenEconomics"));
  assert.ok(router.includes("aws-token-missing-connection"), "missing connection UUID must not fall back to generic dashboard");
});

test("AWS panel never renders Azure setup guidance or hardcoded attribution claims", () => {
  assert.ok(!/Diagnostic Settings/i.test(panel), "no Azure Monitor diagnostic settings guidance in AWS panel");
  assert.ok(!/Azure Monitor|Log Analytics/i.test(panel));
  assert.ok(!/100% reconciled/i.test(panel), "no hardcoded 100% reconciliation claim");
  assert.ok(!/2026-09/.test(panel), "September acceptance dates are not production defaults");
});

test("Default is latest-available period with explicit user override and recovery action", () => {
  assert.ok(panel.includes('useState<string>("auto")'));
  assert.ok(!panel.includes('useState<string>("7d")'));
  assert.ok(panel.includes("View Latest Available Billing Data"));
  assert.ok(panel.includes("aws-view-latest-billing"));
  assert.ok(api.includes('opts?.dateRange || "auto"'));
});

test("Missing operational evidence renders Unavailable rather than zero", () => {
  assert.ok(panel.includes("hasOperationalEvidence"));
  assert.ok(panel.includes('val ?? "Unavailable"'));
  assert.ok(panel.includes("aws-token-privacy-note"));
});

test("Generic Azure/GCP dashboard keeps its provider-specific guidance", () => {
  assert.ok(/Diagnostic Settings/.test(section), "Azure guidance preserved in the generic dashboard");
  assert.ok(section.includes("const GenericTokenEconomics"));
});

test("Recovered-history sections never present empty data as confirmed zero", () => {
  assert.ok(panel.includes("aws-token-monthly-trend"));
  assert.ok(panel.includes("aws-token-daily-trend"));
  assert.ok(panel.includes("aws-token-anomaly"));
  // queried months with no billing are labelled as such, never rendered as a numeric $0 bar
  assert.ok(panel.includes("queried: no AI billing returned"));
  assert.ok(panel.includes("aws-token-ops-persisted"));
  assert.ok(!/Math\.random|fabricat|synthetic data/i.test(panel.replace(/never.{0,40}fabricat\w*/gi, "")));
});
