import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

describe("AI Panel Visibility", () => {
  it("Exactly 1 mount of FinOpsAiAnalysisSection in ExecutiveCostScreen.tsx", () => {
    const execScreenPath = path.join(SRC, "components/finops/ExecutiveCostScreen.tsx");
    const content = fs.readFileSync(execScreenPath, "utf-8");

    const matches = content.match(/<FinOpsAiAnalysisSection/g);
    expect(matches, "FinOpsAiAnalysisSection must be rendered in ExecutiveCostScreen.tsx").toBeTruthy();
    expect(
      matches!.length,
      `FinOpsAiAnalysisSection must appear exactly once in ExecutiveCostScreen.tsx, but found ${matches!.length}`
    ).toBe(1);
  });

  it("FinOpsAiAnalysisSection is mounted exclusively on Executive Overview screen", () => {
    const finopsViewPath = path.join(SRC, "components/FinOpsCommandCenterView.tsx");
    const content = fs.readFileSync(finopsViewPath, "utf-8");

    expect(
      content.includes('activeScreen === "executive"') && content.includes("<ExecutiveCostScreen"),
      "FinOpsCommandCenterView must render ExecutiveCostScreen exclusively when activeScreen === 'executive'"
    ).toBe(true);

    for (const screenFile of [
      "CostDbuIntelligenceScreen.tsx",
      "AiTokenIntelligenceScreen.tsx",
      "OptimizationAdvisorScreen.tsx",
      "AnomaliesAlertsScreen.tsx",
    ]) {
      const screenContent = fs.readFileSync(
        path.join(SRC, "components/finops", screenFile),
        "utf-8"
      );
      expect(
        screenContent.includes("<FinOpsAiAnalysisSection"),
        `FinOpsAiAnalysisSection must NOT appear inside ${screenFile}`
      ).toBe(false);
    }
  });

  it("Panel is absent on all non-overview FinOps modules", () => {
    const finopsViewPath = path.join(SRC, "components/FinOpsCommandCenterView.tsx");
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
      const modHeaderPattern = new RegExp(
        `activeModule === ["']${mod}["'][\\s\\S]*?(?:activeModule ===|\\n\\s*\\)\\s*\\}\\s*<\\/main>)`
      );
      const match = content.match(modHeaderPattern);
      if (match) {
        expect(
          match[0].includes("<FinOpsAiAnalysisSection"),
          `FinOpsAiAnalysisSection must NOT appear inside activeModule === '${mod}'`
        ).toBe(false);
      }
    }
  });

  it("Panel is absent across all 11 Workspace & Operations modules", () => {
    const opsViewPath = path.join(SRC, "components/DatabricksWorkspaceDetailView.tsx");
    const content = fs.readFileSync(opsViewPath, "utf-8");

    expect(
      content.includes("<FinOpsAiAnalysisSection"),
      "DatabricksWorkspaceDetailView.tsx must contain 0 occurrences of FinOpsAiAnalysisSection"
    ).toBe(false);
  });

  it("Executive Overview preserves decision actions, evidence modal, and navigation", () => {
    const execScreenPath = path.join(SRC, "components/finops/ExecutiveCostScreen.tsx");
    const content = fs.readFileSync(execScreenPath, "utf-8");

    expect(
      content.includes('moduleId="overview"'),
      "FinOpsAiAnalysisSection must pass moduleId='overview'"
    ).toBe(true);
    expect(content.includes("onSelectKpi"), "ExecutiveCostScreen must wire onSelectKpi").toBe(true);
    expect(
      content.includes("onInspectIngestion"),
      "ExecutiveCostScreen must wire onInspectIngestion"
    ).toBe(true);
    expect(
      content.includes("onNavigateScreen"),
      "ExecutiveCostScreen must wire onNavigateScreen"
    ).toBe(true);
  });
});
