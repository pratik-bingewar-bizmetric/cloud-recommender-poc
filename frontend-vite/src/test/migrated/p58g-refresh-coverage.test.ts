import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

describe("Phase 05.8-G Refresh Coverage", () => {
  it("mounts RefreshCoordinatorProvider in ProtectedRoute", () => {
    const layout = fs.readFileSync(path.join(SRC, "routes/ProtectedRoute.tsx"), "utf8");
    expect(layout.includes("RefreshCoordinatorProvider")).toBe(true);
  });

  it("exposes Data Refresh & Sync tab in SettingsView", () => {
    const settings = fs.readFileSync(path.join(SRC, "components/SettingsView.tsx"), "utf8");
    expect(settings.includes('"data-refresh"')).toBe(true);
    expect(settings.includes("RefreshSettingsPanel")).toBe(true);
    expect(settings.includes("RefreshHistoryTable")).toBe(true);
  });

  it("wires RefreshButton and useRefreshManager across all data-bearing pages and tabs", () => {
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
      const src = fs.readFileSync(path.join(SRC, rel), "utf8");
      expect(src.includes("RefreshButton"), `${rel} must render RefreshButton`).toBe(true);
      expect(src.includes("useRefreshManager"), `${rel} must use useRefreshManager`).toBe(true);
    }

    const tokenEcon = fs.readFileSync(
      path.join(SRC, "components/SectionTokenEconomics.tsx"),
      "utf8"
    );
    expect(tokenEcon.includes("RefreshButton")).toBe(true);
  });

  it("does not use window.location.reload() in RefreshControls or refreshCoordinator", () => {
    const controls = fs.readFileSync(
      path.join(SRC, "components/shared/RefreshControls.tsx"),
      "utf8"
    );
    const coord = fs.readFileSync(path.join(SRC, "lib/refreshCoordinator.tsx"), "utf8");
    expect(controls.includes("window.location.reload")).toBe(false);
    expect(coord.includes("window.location.reload")).toBe(false);
  });

  it("implements presence heartbeat, visibility pause, and ACTIVE_SESSION_ONLY UI states", () => {
    const coord = fs.readFileSync(path.join(SRC, "lib/refreshCoordinator.tsx"), "utf8");
    const controls = fs.readFileSync(
      path.join(SRC, "components/shared/RefreshControls.tsx"),
      "utf8"
    );
    expect(coord.includes("sendPresenceHeartbeat")).toBe(true);
    expect(coord.includes("visibilitychange")).toBe(true);
    expect(coord.includes("pagehide")).toBe(true);
    expect(controls.includes("PAUSED_INACTIVE")).toBe(true);
    expect(controls.includes("refresh-state-badge")).toBe(true);
  });
});
