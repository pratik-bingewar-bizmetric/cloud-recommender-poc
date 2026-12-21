import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

describe("Phase 05.8-B KPI and Layout Guards", () => {
  it("AiTokenIntelligenceScreen does not fall back to Object.values(kpis)[0] or monetary KPIs for token volume", () => {
    const filePath = path.join(SRC, "components/finops/AiTokenIntelligenceScreen.tsx");
    const content = fs.readFileSync(filePath, "utf8");

    expect(
      content.includes("Object.values(kpis)[0]"),
      "Must not use Object.values(kpis)[0] as a fallback"
    ).toBe(false);

    const tokenBlockMatch = content.match(/const tokenKpi[\s\S]*?const costKpi/);
    expect(tokenBlockMatch, "Expected tokenKpi declaration block").toBeTruthy();
    const tokenBlock = tokenBlockMatch![0];

    expect(
      /ai_spend|token_cost|total_ai_cost|cost_mtd/.test(tokenBlock),
      "tokenKpi must never fall back to monetary KPIs"
    ).toBe(false);
    expect(
      tokenBlock.includes("kpis.total_tokens ?? kpis.ai_tokens"),
      "tokenKpi must only read total_tokens or ai_tokens"
    ).toBe(true);
    expect(
      tokenBlock.includes("kpis.input_tokens?.value") &&
        tokenBlock.includes("kpis.output_tokens?.value"),
      "tokenKpi calculation should support finite input_tokens + output_tokens sum"
    ).toBe(true);
    expect(
      content.includes('resolvedTokenValue === 0\n        ? "verified_zero"') ||
        content.includes('resolvedTokenValue === 0\r\n        ? "verified_zero"'),
      "Numeric 0 token volume must be preserved as verified_zero"
    ).toBe(true);
  });

  it("ExecutiveCostScreen Workspace & Cloud Comparison table prevents clipping with table-fixed and truncate", () => {
    const filePath = path.join(SRC, "components/finops/ExecutiveCostScreen.tsx");
    const content = fs.readFileSync(filePath, "utf8");

    const sectionMatch = content.match(/Workspace & Cloud Comparison[\s\S]*?<\/table>/);
    expect(sectionMatch, "Expected Workspace & Cloud Comparison table").toBeTruthy();
    const tableSection = sectionMatch![0];

    expect(
      tableSection.includes("table-fixed w-full"),
      "Workspace & Cloud Comparison table must use table-fixed w-full"
    ).toBe(true);
    expect(
      tableSection.includes("truncate") && tableSection.includes("title={d.driver}"),
      "Workspace / Driver cell must truncate long names with full title tooltip"
    ).toBe(true);
    expect(
      tableSection.includes("whitespace-nowrap"),
      "Spend and Signal columns must use whitespace-nowrap"
    ).toBe(true);
  });
});
