import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  dataSourceAvailability,
  discoveryState,
  permissionHealth,
  resourceComposition,
} from "../../lib/configurationSummary";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const src = (rel: string) => fs.readFileSync(path.join(SRC, rel), "utf-8");

describe("U6.2 Configuration & Static Guards", () => {
  it("permission health never claims verification without evidence", () => {
    expect(permissionHealth(null).state).toBe("unknown");
    expect(permissionHealth({ status: "connected", integrations: [] } as never).state).toBe(
      "unknown"
    );
    expect(permissionHealth({ status: "connected" } as never).state).toBe("unknown");
    expect(permissionHealth({ status: "auth_failed" } as never).state).toBe(
      "authentication_required"
    );
    expect(permissionHealth({ status: "permission_denied" } as never).state).toBe("denied");
    const ok = {
      status: "connected",
      integrations: [{ integration: "sts", state: "connected" }],
    } as never;
    expect(permissionHealth(ok).state).toBe("verified");
    const mixed = {
      status: "connected",
      integrations: [
        { integration: "a", state: "connected" },
        { integration: "b", state: "permission_denied" },
      ],
    } as never;
    expect(permissionHealth(mixed).state).toBe("partial");
    const none = {
      status: "connected",
      integrations: [{ integration: "a", state: "unavailable" }],
    } as never;
    expect(permissionHealth(none).state).toBe("denied");
  });

  it("data source availability is null, not zero, when nothing was checked", () => {
    expect(dataSourceAvailability(null, null)).toEqual({ available: null, total: null });
    expect(
      dataSourceAvailability({ integrations: [] } as never, { services_status: [] })
    ).toEqual({ available: null, total: null });
    expect(
      dataSourceAvailability(null, {
        services_status: [{ status: "SUCCESS" }, { status: "PERMISSION_DENIED" }] as never,
      })
    ).toEqual({ available: 1, total: 2 });
  });

  it("resource composition only reflects real discovered resources", () => {
    expect(resourceComposition(null)).toEqual([]);
    expect(resourceComposition([])).toEqual([]);
    const c = resourceComposition([
      { category: "storage", resource_type: "S3" },
      { category: "storage", resource_type: "S3" },
      { category: "", resource_type: "IAM Role" },
    ]);
    expect(c).toEqual([
      { label: "storage", value: 2 },
      { label: "IAM Role", value: 1 },
    ]);
  });

  it("discovery state distinguishes loading, failed, complete and not run", () => {
    expect(discoveryState({ loading: true, failed: false, hasResult: false })).toBe("loading");
    expect(discoveryState({ loading: false, failed: true, hasResult: false })).toBe("failed");
    expect(discoveryState({ loading: false, failed: false, hasResult: true })).toBe("complete");
    expect(discoveryState({ loading: false, failed: false, hasResult: false })).toBe("not_run");
  });

  it("global loading bar is indeterminate: no simulated percentage", () => {
    const bar = src("components/shared/TopLoadingProgressBar.tsx");
    expect(
      !bar.includes("setProgress") &&
        !bar.includes("aria-valuenow") &&
        !bar.includes("setInterval")
    ).toBe(true);
  });

  it("no fabricated progress percentage is passed to any loading indicator", () => {
    const cfg = src("components/ConfigurationView.tsx");
    expect(
      /progressPct:\s*\d/.test(cfg),
      "ConfigurationView must not pass a fixed progressPct"
    ).toBe(false);
  });

  it("Configuration no longer fabricates discovery values", () => {
    const cfg = src("components/ConfigurationView.tsx");
    expect(
      cfg.includes("total_resources ?? 0"),
      "unknown resource count must not default to 0"
    ).toBe(false);
    expect(
      cfg.includes('"eu-north-1"'),
      "scanned regions must not default to a hard-coded region"
    ).toBe(false);
    expect(
      cfg.includes("Read-Only Enforced"),
      "no read-only IAM claim in the configuration header"
    ).toBe(false);
    expect(cfg.includes("ConfigurationSummary"), "summary grid and discovery KPIs are used").toBe(
      true
    );
    expect(
      cfg.includes('data-testid="config-action-bar"') && cfg.includes("sticky bottom-0"),
      "sticky action bar"
    ).toBe(true);
    expect(cfg.includes("Continue to Monitoring")).toBe(true);
  });

  it("filter changes and shared components never trigger paid or AI calls", () => {
    const files = [
      "components/shared/DateRangeSelector.tsx",
      "components/shared/FilterToolbar.tsx",
      "components/shared/AIAnalysisWorkflow.tsx",
      "components/shared/AnimatedDataLoader.tsx",
      "components/ConfigurationSummary.tsx",
      "lib/useGuardedRequest.ts",
      "lib/dashboardFilters.ts",
    ];
    for (const f of files) {
      const s = src(f);
      expect(/from ["'][^"']*lib\/api["']/.test(s), `${f} must not import provider APIs`).toBe(
        false
      );
      expect(
        /generate|groq|sync|recover|retrieve/i.test(
          s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "")
        ),
        `${f} must not reference paid/AI actions`
      ).toBe(false);
    }
  });

  it("AI workflow only advances from reported state (no timers)", () => {
    const s = src("components/shared/AIAnalysisWorkflow.tsx");
    expect(!s.includes("setTimeout") && !s.includes("setInterval")).toBe(true);
  });

  it("session restore keeps the selected connection on refresh", () => {
    const ctx = src("context/ActiveCloudContext.tsx");
    expect(ctx.includes('getItem("finops_active_conn_id")') && ctx.includes("isRestoring")).toBe(
      true
    );
    expect(src("pages/ConfigurationPage.tsx").includes("isRestoring")).toBe(true);
  });

  it("known false-zero patterns were corrected", () => {
    const fin = src("components/FinOpsCommandCenterView.tsx");
    expect(fin.includes("(ingestionStatus?.total_dbu_consumed ?? 0).toLocaleString()")).toBe(
      false
    );
    expect(
      fin.includes("t.actual ?? 0) / max) * 160"),
      "trend line must not plot missing days as zero"
    ).toBe(false);
    const mon = src("components/SectionCentralizedMonitoring.tsx");
    expect(mon.includes("infrastructure_resources_count ?? 0")).toBe(false);
  });
});
