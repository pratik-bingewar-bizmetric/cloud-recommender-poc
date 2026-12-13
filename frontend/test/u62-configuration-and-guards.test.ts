import test from "node:test";
import assert from "node:assert";
import fs from "node:fs";
import path from "node:path";
import {
  dataSourceAvailability,
  discoveryState,
  permissionHealth,
  resourceComposition,
} from "../src/lib/configurationSummary";

const src = (rel: string) => fs.readFileSync(path.resolve(__dirname, "../src", rel), "utf-8");

test("permission health never claims verification without evidence", () => {
  assert.strictEqual(permissionHealth(null).state, "unknown");
  assert.strictEqual(permissionHealth({ status: "connected", integrations: [] } as never).state, "unknown");
  assert.strictEqual(permissionHealth({ status: "connected" } as never).state, "unknown");
  assert.strictEqual(permissionHealth({ status: "auth_failed" } as never).state, "authentication_required");
  assert.strictEqual(permissionHealth({ status: "permission_denied" } as never).state, "denied");
  const ok = { status: "connected", integrations: [{ integration: "sts", state: "connected" }] } as never;
  assert.strictEqual(permissionHealth(ok).state, "verified");
  const mixed = {
    status: "connected",
    integrations: [
      { integration: "a", state: "connected" },
      { integration: "b", state: "permission_denied" },
    ],
  } as never;
  assert.strictEqual(permissionHealth(mixed).state, "partial");
  const none = { status: "connected", integrations: [{ integration: "a", state: "unavailable" }] } as never;
  assert.strictEqual(permissionHealth(none).state, "denied");
});

test("data source availability is null, not zero, when nothing was checked", () => {
  assert.deepStrictEqual(dataSourceAvailability(null, null), { available: null, total: null });
  assert.deepStrictEqual(dataSourceAvailability({ integrations: [] } as never, { services_status: [] }), { available: null, total: null });
  assert.deepStrictEqual(
    dataSourceAvailability(null, { services_status: [{ status: "SUCCESS" }, { status: "PERMISSION_DENIED" }] as never }),
    { available: 1, total: 2 }
  );
});

test("resource composition only reflects real discovered resources", () => {
  assert.deepStrictEqual(resourceComposition(null), []);
  assert.deepStrictEqual(resourceComposition([]), []);
  const c = resourceComposition([
    { category: "storage", resource_type: "S3" },
    { category: "storage", resource_type: "S3" },
    { category: "", resource_type: "IAM Role" },
  ]);
  assert.deepStrictEqual(c, [
    { label: "storage", value: 2 },
    { label: "IAM Role", value: 1 },
  ]);
});

test("discovery state distinguishes loading, failed, complete and not run", () => {
  assert.strictEqual(discoveryState({ loading: true, failed: false, hasResult: false }), "loading");
  assert.strictEqual(discoveryState({ loading: false, failed: true, hasResult: false }), "failed");
  assert.strictEqual(discoveryState({ loading: false, failed: false, hasResult: true }), "complete");
  assert.strictEqual(discoveryState({ loading: false, failed: false, hasResult: false }), "not_run");
});

test("global loading bar is indeterminate: no simulated percentage", () => {
  const bar = src("components/shared/TopLoadingProgressBar.tsx");
  assert.ok(!bar.includes("setProgress") && !bar.includes("aria-valuenow") && !bar.includes("setInterval"));
});

test("no fabricated progress percentage is passed to any loading indicator", () => {
  const cfg = src("components/ConfigurationView.tsx");
  assert.ok(!/progressPct:\s*\d/.test(cfg), "ConfigurationView must not pass a fixed progressPct");
});

test("Configuration no longer fabricates discovery values", () => {
  const cfg = src("components/ConfigurationView.tsx");
  assert.ok(!cfg.includes("total_resources ?? 0"), "unknown resource count must not default to 0");
  assert.ok(!cfg.includes('"eu-north-1"'), "scanned regions must not default to a hard-coded region");
  assert.ok(!cfg.includes("Read-Only Enforced"), "no read-only IAM claim in the configuration header");
  assert.ok(cfg.includes("ConfigurationSummary"), "summary grid and discovery KPIs are used");
  assert.ok(cfg.includes('data-testid="config-action-bar"') && cfg.includes("sticky bottom-0"), "sticky action bar");
  assert.ok(cfg.includes("Continue to Monitoring"));
});

test("filter changes and shared components never trigger paid or AI calls", () => {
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
    assert.ok(!/from "@\/lib\/api"/.test(s), `${f} must not import provider APIs`);
    assert.ok(!/generate|groq|sync|recover|retrieve/i.test(s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "")), `${f} must not reference paid/AI actions`);
  }
});

test("AI workflow only advances from reported state (no timers)", () => {
  const s = src("components/shared/AIAnalysisWorkflow.tsx");
  assert.ok(!s.includes("setTimeout") && !s.includes("setInterval"));
});

test("session restore keeps the selected connection on refresh", () => {
  const ctx = src("context/ActiveCloudContext.tsx");
  assert.ok(ctx.includes('getItem("finops_active_conn_id")') && ctx.includes("isRestoring"));
  assert.ok(src("app/page.tsx").includes("isRestoring"));
});

test("known false-zero patterns were corrected", () => {
  const fin = src("components/FinOpsCommandCenterView.tsx");
  assert.ok(!fin.includes("(ingestionStatus?.total_dbu_consumed ?? 0).toLocaleString()"));
  assert.ok(!fin.includes("t.actual ?? 0) / max) * 160"), "trend line must not plot missing days as zero");
  const mon = src("components/SectionCentralizedMonitoring.tsx");
  assert.ok(!mon.includes("infrastructure_resources_count ?? 0"));
});
