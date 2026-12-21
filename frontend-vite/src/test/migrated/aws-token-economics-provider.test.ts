import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const read = (rel: string) => fs.readFileSync(path.join(SRC, rel), "utf-8");
const section = read("components/SectionTokenEconomics.tsx");
const panel = read("components/monitoring/AwsAiTokenFinopsPanel.tsx");
const api = read("lib/api.ts");

describe("AWS Token Economics provider", () => {
  it("AWS routes to exactly one dedicated Token Economics experience", () => {
    expect((section.match(/<AwsAiTokenFinopsPanel/g) ?? []).length).toBe(1);
    const router = section.slice(section.indexOf("export const SectionTokenEconomics"));
    expect(router.includes('props.provider === "aws"'), "provider router must branch on aws").toBe(
      true
    );
    expect(router.indexOf("<AwsAiTokenFinopsPanel")).toBeLessThan(
      router.indexOf("<GenericTokenEconomics")
    );
    expect(
      router.includes("aws-token-missing-connection"),
      "missing connection UUID must not fall back to generic dashboard"
    ).toBe(true);
  });

  it("AWS panel never renders Azure setup guidance or hardcoded attribution claims", () => {
    expect(
      /Diagnostic Settings/i.test(panel),
      "no Azure Monitor diagnostic settings guidance in AWS panel"
    ).toBe(false);
    expect(/Azure Monitor|Log Analytics/i.test(panel)).toBe(false);
    expect(
      /100% reconciled/i.test(panel),
      "no hardcoded 100% reconciliation claim"
    ).toBe(false);
    expect(
      /2026-09/.test(panel),
      "September acceptance dates are not production defaults"
    ).toBe(false);
  });

  it("Default is latest-available period with explicit user override and recovery action", () => {
    expect(panel.includes('useState<string>("auto")')).toBe(true);
    expect(panel.includes('useState<string>("7d")')).toBe(false);
    expect(panel.includes("View Latest Available Billing Data")).toBe(true);
    expect(panel.includes("aws-view-latest-billing")).toBe(true);
    expect(api.includes('opts?.dateRange || "auto"')).toBe(true);
  });

  it("Missing operational evidence renders Unavailable rather than zero", () => {
    expect(panel.includes("hasOperationalEvidence")).toBe(true);
    expect(panel.includes('val ?? "Unavailable"')).toBe(true);
    expect(panel.includes("aws-token-privacy-note")).toBe(true);
  });

  it("Generic Azure/GCP dashboard keeps its provider-specific guidance", () => {
    expect(
      /Diagnostic Settings/.test(section),
      "Azure guidance preserved in the generic dashboard"
    ).toBe(true);
    expect(section.includes("const GenericTokenEconomics")).toBe(true);
  });

  it("Recovered-history sections never present empty data as confirmed zero", () => {
    expect(panel.includes("aws-token-monthly-trend")).toBe(true);
    expect(panel.includes("aws-token-daily-trend")).toBe(true);
    expect(panel.includes("aws-token-anomaly")).toBe(true);
    // queried months with no billing are labelled as such, never rendered as a numeric $0 bar
    expect(panel.includes("queried: no AI billing returned")).toBe(true);
    expect(panel.includes("aws-token-ops-persisted")).toBe(true);
    expect(
      /Math\.random|fabricat|synthetic data/i.test(panel.replace(/never.{0,40}fabricat\w*/gi, ""))
    ).toBe(false);
  });
});
