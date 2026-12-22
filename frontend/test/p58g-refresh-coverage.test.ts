import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

const ROOT = path.resolve(process.cwd(), "src");

test("Phase 05.8-G: mounts RefreshCoordinatorProvider in RootLayout", () => {
  const layout = fs.readFileSync(path.join(ROOT, "app/layout.tsx"), "utf8");
  assert.ok(layout.includes("RefreshCoordinatorProvider"));
});

test("Phase 05.8-G: exposes Data Refresh & Sync tab in SettingsView", () => {
  const settings = fs.readFileSync(path.join(ROOT, "components/SettingsView.tsx"), "utf8");
  assert.ok(settings.includes('"data-refresh"'));
  assert.ok(settings.includes("RefreshSettingsPanel"));
  assert.ok(settings.includes("RefreshHistoryTable"));
});

test("Phase 05.8-G: wires RefreshButton and useRefreshManager across all data-bearing pages and tabs", () => {
  const requiredComponents = [
    "components/FinOpsCommandCenterView.tsx",
    "components/ConnectCloudView.tsx",
    "components/ConfigurationView.tsx",
    "components/SectionCentralizedMonitoring.tsx",
    "components/AwsResourceDiscoveryView.tsx",
    "components/AzureHistoricalBillingPanel.tsx",
    "components/AzureTokenEconomicsPanel.tsx",
    "components/DatabricksWorkspaceDetailView.tsx",
    "components/DashboardView.tsx",
    "components/SectionCostWaste.tsx",
  ];
  for (const rel of requiredComponents) {
    const src = fs.readFileSync(path.join(ROOT, rel), "utf8");
    assert.ok(src.includes("RefreshButton"), `${rel} must render RefreshButton`);
    assert.ok(src.includes("useRefreshManager"), `${rel} must use useRefreshManager`);
  }

  const tokenEcon = fs.readFileSync(path.join(ROOT, "components/SectionTokenEconomics.tsx"), "utf8");
  assert.ok(tokenEcon.includes("RefreshButton"));
});

test("Phase 05.8-G: does not use window.location.reload() in RefreshControls or refreshCoordinator", () => {
  const controls = fs.readFileSync(path.join(ROOT, "components/shared/RefreshControls.tsx"), "utf8");
  const coord = fs.readFileSync(path.join(ROOT, "lib/refreshCoordinator.tsx"), "utf8");
  assert.ok(!controls.includes("window.location.reload"));
  assert.ok(!coord.includes("window.location.reload"));
});

test("Phase 05.8-G.1: implements presence heartbeat, visibility pause, and ACTIVE_SESSION_ONLY UI states", () => {
  const coord = fs.readFileSync(path.join(ROOT, "lib/refreshCoordinator.tsx"), "utf8");
  const controls = fs.readFileSync(path.join(ROOT, "components/shared/RefreshControls.tsx"), "utf8");
  assert.ok(coord.includes("sendPresenceHeartbeat"));
  assert.ok(coord.includes("visibilitychange"));
  assert.ok(coord.includes("pagehide"));
  assert.ok(controls.includes("PAUSED_INACTIVE"));
  assert.ok(controls.includes("refresh-state-badge"));
});
