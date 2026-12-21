import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

describe("FinOps Navigation & Connection Integrity", () => {
  it("Unified Navigation: Standalone FinOps Application group is removed and unified under Databricks Workspace", () => {
    const sidebarPath = path.join(SRC, "components/Sidebar.tsx");
    const content = fs.readFileSync(sidebarPath, "utf-8");

    expect(
      content.includes("Databricks Workspace"),
      "Sidebar.tsx must contain 'Databricks Workspace' as the main parent navigation label"
    ).toBe(true);
    expect(
      content.includes('<span className="truncate">FinOps Application</span>'),
      "Sidebar.tsx must remove the standalone FinOps Application parent button"
    ).toBe(false);
    expect(
      content.includes("connectionView"),
      "Sidebar.tsx must render the single shared connection view (no local status logic)"
    ).toBe(true);
    expect(
      content.includes("642006393507276"),
      "Sidebar.tsx must not hardcode a workspace ID"
    ).toBe(false);
  });

  it("Unified Navigation: Hierarchy contains two visually distinct section headings", () => {
    const sidebarPath = path.join(SRC, "components/Sidebar.tsx");
    const content = fs.readFileSync(sidebarPath, "utf-8");

    expect(
      content.includes("WORKSPACE &amp; OPERATIONS") || content.includes("WORKSPACE & OPERATIONS"),
      "Sidebar.tsx must contain 'WORKSPACE & OPERATIONS' section heading"
    ).toBe(true);
    expect(
      content.includes("FINOPS &amp; COST INTELLIGENCE") ||
        content.includes("FINOPS & COST INTELLIGENCE"),
      "Sidebar.tsx must contain 'FINOPS & COST INTELLIGENCE' section heading"
    ).toBe(true);
  });

  it("Unified Navigation: Section A (Workspace & Operations) contains 11 modules in exact order", () => {
    const sidebarPath = path.join(SRC, "components/Sidebar.tsx");
    const content = fs.readFileSync(sidebarPath, "utf-8");

    const expectedOpsModules = [
      { id: "overview", label: "Overview" },
      { id: "clusters", label: "Clusters" },
      { id: "warehouses", label: "Warehouses" },
      { id: "jobs", label: "Jobs & Workflows" },
      { id: "pipelines", label: "Pipelines" },
      { id: "serving", label: "Model Serving" },
      { id: "catalog", label: "Unity Catalog" },
      { id: "apps", label: "Databricks Apps" },
      { id: "system_tables", label: "System Tables" },
      { id: "query_history", label: "Query History" },
      { id: "audit", label: "Audit & Governance" },
    ];

    let lastIndex = -1;
    for (const mod of expectedOpsModules) {
      const itemMatch = `id: "${mod.id}"`;
      const labelMatch = `label: "${mod.label}"`;
      const itemIdx = content.indexOf(itemMatch);
      const labelIdx = content.indexOf(labelMatch);

      expect(
        itemIdx,
        `Operations module ${mod.id} must be defined in Sidebar.tsx`
      ).toBeGreaterThan(0);
      expect(
        labelIdx,
        `Operations module label ${mod.label} must be defined in Sidebar.tsx`
      ).toBeGreaterThan(0);
      expect(
        itemIdx,
        `Operations module ${mod.id} (${mod.label}) must appear in sequence after previous module`
      ).toBeGreaterThan(lastIndex);
      lastIndex = itemIdx;
    }
  });

  it("Unified Navigation: Section B (FinOps & Cost Intelligence) contains 10 modules in exact order with Executive Overview", () => {
    const sidebarPath = path.join(SRC, "components/Sidebar.tsx");
    const content = fs.readFileSync(sidebarPath, "utf-8");

    const expectedFinOpsModules = [
      { id: "overview", label: "Executive Overview" },
      { id: "cost", label: "Cost Explorer" },
      { id: "allocation", label: "Cost Allocation" },
      { id: "chargeback", label: "Cost & Billing" },
      { id: "forecast", label: "Forecast & Budgets" },
      { id: "anomaly", label: "Anomaly Detection" },
      { id: "recommend", label: "Optimization Advisor" },
      { id: "ai", label: "AI Economics" },
      { id: "governance", label: "Governance & Policies" },
      { id: "reports", label: "Reports & Audit" },
    ];

    let lastIndex = -1;
    for (const mod of expectedFinOpsModules) {
      const itemMatch = `id: "${mod.id}"`;
      const labelMatch = `label: "${mod.label}"`;
      const itemIdx = content.indexOf(itemMatch, content.indexOf("finopsIntelligenceNav"));
      const labelIdx = content.indexOf(labelMatch, content.indexOf("finopsIntelligenceNav"));

      expect(
        itemIdx,
        `FinOps module ${mod.id} must be defined in Sidebar.tsx`
      ).toBeGreaterThan(0);
      expect(
        labelIdx,
        `FinOps module label ${mod.label} must be defined in Sidebar.tsx`
      ).toBeGreaterThan(0);
      expect(
        itemIdx,
        `FinOps module ${mod.id} (${mod.label}) must appear in sequence after previous module`
      ).toBeGreaterThan(lastIndex);
      lastIndex = itemIdx;
    }
  });

  it("Unified Navigation: Forecast & Budgets and Optimization Advisor icons are certified", () => {
    const sidebarPath = path.join(SRC, "components/Sidebar.tsx");
    const content = fs.readFileSync(sidebarPath, "utf-8");

    expect(
      content.includes("ChartNoAxesCombined"),
      "Sidebar.tsx must import and use ChartNoAxesCombined for Forecast & Budgets"
    ).toBe(true);
    expect(
      content.includes("Lightbulb"),
      "Sidebar.tsx must import and use Lightbulb for Optimization Advisor"
    ).toBe(true);

    const forecastMatch = content.match(
      /id:\s*"forecast",[\s\S]*?label:\s*"Forecast & Budgets",[\s\S]*?icon:\s*<ChartNoAxesCombined/
    );
    expect(
      forecastMatch,
      "Forecast & Budgets must map id 'forecast' and ChartNoAxesCombined icon"
    ).toBeTruthy();

    const advisorMatch = content.match(
      /id:\s*"recommend",[\s\S]*?label:\s*"Optimization Advisor",[\s\S]*?icon:\s*<Lightbulb/
    );
    expect(
      advisorMatch,
      "Optimization Advisor must map id 'recommend' and Lightbulb icon"
    ).toBeTruthy();
  });

  it("Unified View: FinOpsCommandCenterView consolidates into 5 business-focused screens", () => {
    const viewPath = path.join(SRC, "components/FinOpsCommandCenterView.tsx");
    const content = fs.readFileSync(viewPath, "utf-8");

    for (const screen of [
      "ExecutiveCostScreen",
      "CostDbuIntelligenceScreen",
      "AiTokenIntelligenceScreen",
      "OptimizationAdvisorScreen",
      "AnomaliesAlertsScreen",
    ]) {
      expect(content.includes(screen), `FinOpsCommandCenterView must mount ${screen}`).toBe(true);
    }
  });

  it("Unified View: OptimizationAdvisorScreen implements evidence-backed advisor functionality", () => {
    const advPath = path.join(SRC, "components/finops/OptimizationAdvisorScreen.tsx");
    const content = fs.readFileSync(advPath, "utf-8");

    expect(
      content.includes("Approve") || content.includes("onDecisionAction"),
      "Optimization Advisor must provide decision actions"
    ).toBe(true);
    expect(
      content.includes("Evidence") || content.includes("evidence"),
      "Optimization Advisor must provide evidence viewing"
    ).toBe(true);
    expect(
      content.includes("Overlap") || content.includes("overlap"),
      "Optimization Advisor must implement savings overlap prevention"
    ).toBe(true);
  });

  it("M1 Connection Integrity: Real health status states and no hardcoded unrelated workspace IDs", () => {
    const sidebarContent = fs.readFileSync(path.join(SRC, "components/Sidebar.tsx"), "utf-8");
    const detailContent = fs.readFileSync(
      path.join(SRC, "components/DatabricksWorkspaceDetailView.tsx"),
      "utf-8"
    );
    const finopsContent = fs.readFileSync(
      path.join(SRC, "components/FinOpsCommandCenterView.tsx"),
      "utf-8"
    );
    const stateContent = fs.readFileSync(path.join(SRC, "lib/connectionState.ts"), "utf-8");

    for (const state of [
      "CONNECTED",
      "DISCONNECTED",
      "AUTHENTICATION_REQUIRED",
      "ACCESS_DENIED",
      "ERROR",
      "NOT_CONFIGURED",
    ]) {
      expect(stateContent.includes(state), `connectionState.ts must define ${state}`).toBe(true);
    }

    for (const [name, content] of [
      ["Sidebar.tsx", sidebarContent],
      ["DatabricksWorkspaceDetailView.tsx", detailContent],
      ["FinOpsCommandCenterView.tsx", finopsContent],
    ] as const) {
      expect(content.includes("connectionView"), `${name} must use the shared connectionView`).toBe(
        true
      );
      expect(
        !content.includes("effectiveConnectionStatus") && !content.includes('case "auth_failed"'),
        `${name} must not derive its own connection badge`
      ).toBe(true);
    }

    expect(
      finopsContent.includes("adb-7840192837148901"),
      "FinOpsCommandCenterView.tsx must not contain unrelated workspace adb-7840192837148901"
    ).toBe(false);
    expect(
      finopsContent.includes('label="Azure Dev Connected"'),
      "FinOpsCommandCenterView.tsx must not hardcode static Azure Dev Connected badge"
    ).toBe(false);
  });
});
