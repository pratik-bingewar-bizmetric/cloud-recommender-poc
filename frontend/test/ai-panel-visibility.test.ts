import test from "node:test";
import assert from "node:assert";
import fs from "node:fs";
import path from "node:path";

test("AI Panel Visibility: Exactly 1 mount of FinOpsAiAnalysisSection in ExecutiveCostScreen.tsx", () => {
  const execScreenPath = path.resolve(__dirname, "../src/components/finops/ExecutiveCostScreen.tsx");
  const content = fs.readFileSync(execScreenPath, "utf-8");

  const matches = content.match(/<FinOpsAiAnalysisSection/g);
  assert.ok(matches, "FinOpsAiAnalysisSection must be rendered in ExecutiveCostScreen.tsx");
  assert.strictEqual(
    matches.length,
    1,
    `FinOpsAiAnalysisSection must appear exactly once in ExecutiveCostScreen.tsx, but found ${matches.length}`
  );
});

test("AI Panel Visibility: FinOpsAiAnalysisSection is mounted exclusively on Executive Overview screen", () => {
  const finopsViewPath = path.resolve(__dirname, "../src/components/FinOpsCommandCenterView.tsx");
  const content = fs.readFileSync(finopsViewPath, "utf-8");

  assert.ok(
    content.includes('activeScreen === "executive"') && content.includes("<ExecutiveCostScreen"),
    "FinOpsCommandCenterView must render ExecutiveCostScreen exclusively when activeScreen === 'executive'"
  );

  for (const screenFile of [
    "CostDbuIntelligenceScreen.tsx",
    "AiTokenIntelligenceScreen.tsx",
    "OptimizationAdvisorScreen.tsx",
    "AnomaliesAlertsScreen.tsx",
  ]) {
    const screenContent = fs.readFileSync(
      path.resolve(__dirname, "../src/components/finops", screenFile),
      "utf-8"
    );
    assert.ok(
      !screenContent.includes("<FinOpsAiAnalysisSection"),
      `FinOpsAiAnalysisSection must NOT appear inside ${screenFile}`
    );
  }
});

test("AI Panel Visibility: Panel is absent on all non-overview FinOps modules", () => {
  const finopsViewPath = path.resolve(__dirname, "../src/components/FinOpsCommandCenterView.tsx");
  const content = fs.readFileSync(finopsViewPath, "utf-8");

  const nonOverviewModules = [
    "cost",
    "allocation",
    "compute",
    "ai",
    "recommend",
    "forecast",
    "anomaly",
    "settings",
    "data",
    "network",
    "governance",
    "chargeback",
    "workloads",
    "reports",
  ];

  for (const mod of nonOverviewModules) {
    const modHeaderPattern = new RegExp(`activeModule === ["']${mod}["'][\\s\\S]*?(?:activeModule ===|\\n\\s*\\)\\s*\\}\\s*<\\/main>)`);
    const match = content.match(modHeaderPattern);
    if (match) {
      assert.ok(
        !match[0].includes("<FinOpsAiAnalysisSection"),
        `FinOpsAiAnalysisSection must NOT appear inside activeModule === '${mod}'`
      );
    }
  }
});

test("AI Panel Visibility: Panel is absent across all 11 Workspace & Operations modules", () => {
  const opsViewPath = path.resolve(__dirname, "../src/components/DatabricksWorkspaceDetailView.tsx");
  const content = fs.readFileSync(opsViewPath, "utf-8");

  assert.ok(
    !content.includes("<FinOpsAiAnalysisSection"),
    "DatabricksWorkspaceDetailView.tsx must contain 0 occurrences of FinOpsAiAnalysisSection"
  );
});

test("AI Panel Visibility: Executive Overview preserves decision actions, evidence modal, and navigation", () => {
  const execScreenPath = path.resolve(__dirname, "../src/components/finops/ExecutiveCostScreen.tsx");
  const content = fs.readFileSync(execScreenPath, "utf-8");

  // Verify the Executive Overview mount retains props
  assert.ok(
    content.includes('moduleId="overview"'),
    "FinOpsAiAnalysisSection must pass moduleId='overview'"
  );
  assert.ok(
    content.includes("onSelectKpi"),
    "ExecutiveCostScreen must wire onSelectKpi"
  );
  assert.ok(
    content.includes("onInspectIngestion"),
    "ExecutiveCostScreen must wire onInspectIngestion"
  );
  assert.ok(
    content.includes("onNavigateScreen"),
    "ExecutiveCostScreen must wire onNavigateScreen"
  );
});
