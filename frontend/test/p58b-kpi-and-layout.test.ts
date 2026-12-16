import test from "node:test";
import assert from "node:assert";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(__dirname, "..");

test("AiTokenIntelligenceScreen does not fall back to Object.values(kpis)[0] or monetary KPIs for token volume", () => {
  const filePath = path.join(ROOT, "src/components/finops/AiTokenIntelligenceScreen.tsx");
  const content = fs.readFileSync(filePath, "utf8");

  assert.strictEqual(
    content.includes("Object.values(kpis)[0]"),
    false,
    "Must not use Object.values(kpis)[0] as a fallback"
  );

  // Extract the tokenKpi / resolvedTokenValue block and verify no monetary KPI keys are used
  const tokenBlockMatch = content.match(/const tokenKpi[\s\S]*?const costKpi/);
  assert.ok(tokenBlockMatch, "Expected tokenKpi declaration block");
  const tokenBlock = tokenBlockMatch[0];

  assert.strictEqual(
    /ai_spend|token_cost|total_ai_cost|cost_mtd/.test(tokenBlock),
    false,
    "tokenKpi must never fall back to monetary KPIs"
  );
  assert.ok(
    tokenBlock.includes("kpis.total_tokens ?? kpis.ai_tokens"),
    "tokenKpi must only read total_tokens or ai_tokens"
  );
  assert.ok(
    tokenBlock.includes("kpis.input_tokens?.value") && tokenBlock.includes("kpis.output_tokens?.value"),
    "tokenKpi calculation should support finite input_tokens + output_tokens sum"
  );
  assert.ok(
    content.includes('resolvedTokenValue === 0\n        ? "verified_zero"') ||
      content.includes('resolvedTokenValue === 0\r\n        ? "verified_zero"'),
    "Numeric 0 token volume must be preserved as verified_zero"
  );
});

test("ExecutiveCostScreen Workspace & Cloud Comparison table prevents clipping with table-fixed and truncate", () => {
  const filePath = path.join(ROOT, "src/components/finops/ExecutiveCostScreen.tsx");
  const content = fs.readFileSync(filePath, "utf8");

  const sectionMatch = content.match(/Workspace & Cloud Comparison[\s\S]*?<\/table>/);
  assert.ok(sectionMatch, "Expected Workspace & Cloud Comparison table");
  const tableSection = sectionMatch[0];

  assert.ok(
    tableSection.includes("table-fixed w-full"),
    "Workspace & Cloud Comparison table must use table-fixed w-full"
  );
  assert.ok(
    tableSection.includes("truncate") && tableSection.includes("title={d.driver}"),
    "Workspace / Driver cell must truncate long names with full title tooltip"
  );
  assert.ok(
    tableSection.includes("whitespace-nowrap"),
    "Spend and Signal columns must use whitespace-nowrap"
  );
});
