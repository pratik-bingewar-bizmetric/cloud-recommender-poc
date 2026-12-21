import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  deriveConnectionView,
  environmentLabel,
  inventoryCount,
  toIndicatorStatus,
} from "../../lib/connectionState";
import { createRefreshController, formatUpdatedAt } from "../../lib/refreshScheduler";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

const health = (over: Record<string, unknown> = {}) =>
  ({
    connection_id: "c",
    workspace_id: "w1",
    cloud: "azure",
    status: "connected",
    connection_state: "CONNECTED",
    workspace_name: "Dev",
    environment: "development",
    last_discovery_at: "2026-11-13T05:00:00Z",
    discovery_stale: false,
    sql_warehouse: {
      warehouse_id: "wh",
      warehouse_name: "Starter",
      state: "STOPPED",
      sql_available: false,
      message: "needs approval",
    },
    categories_summary: {},
    resource_counts_by_type: { cluster: 1, app: 3 },
    capabilities: [],
    limitations: [],
    ...over,
  }) as never;

describe("Connection State & Refresh Scheduler", () => {
  it("one state: a stopped SQL warehouse never changes workspace connectivity", () => {
    const v = deriveConnectionView({ health: health(), loading: false, requestError: null });
    expect(v.state).toBe("CONNECTED");
    expect(v.tone).toBe("ok");
    expect(v.sqlWarehouse?.state).toBe("STOPPED");
    expect(v.sqlWarehouse?.available).toBe(false);
    expect(toIndicatorStatus(v)).toBe("connected");
  });

  it("every surface gets identical output for identical input (same object semantics)", () => {
    const a = deriveConnectionView({ health: health(), loading: false, requestError: null });
    const b = deriveConnectionView({ health: health(), loading: false, requestError: null });
    expect(a).toEqual(b);
  });

  it("loading shows CHECKING only before the first response; errors are explicit", () => {
    expect(deriveConnectionView({ health: null, loading: true, requestError: null }).state).toBe(
      "CHECKING"
    );
    const err = deriveConnectionView({
      health: null,
      loading: false,
      requestError: "backend unreachable",
    });
    expect(err.state).toBe("ERROR");
    expect(err.reason?.includes("backend unreachable")).toBe(true);
    expect(
      deriveConnectionView({ health: null, loading: false, requestError: null, notConfigured: true })
        .state
    ).toBe("NOT_CONFIGURED");
  });

  it("permission / authentication failures map to explicit states", () => {
    expect(
      deriveConnectionView({
        health: health({ connection_state: "ACCESS_DENIED", last_error: "PERMISSION_DENIED" }),
        loading: false,
        requestError: null,
      }).state
    ).toBe("ACCESS_DENIED");
    const auth = deriveConnectionView({
      health: health({ connection_state: "AUTHENTICATION_REQUIRED" }),
      loading: false,
      requestError: null,
    });
    expect(auth.state).toBe("AUTHENTICATION_REQUIRED");
    expect(toIndicatorStatus(auth)).toBe("auth_failed");
  });

  it("legacy status maps when connection_state is absent", () => {
    expect(
      deriveConnectionView({
        health: health({ connection_state: undefined, status: "ready_to_connect" }),
        loading: false,
        requestError: null,
      }).state
    ).toBe("DISCONNECTED");
    expect(
      deriveConnectionView({
        health: health({ connection_state: undefined, status: "auth_failed" }),
        loading: false,
        requestError: null,
      }).state
    ).toBe("AUTHENTICATION_REQUIRED");
  });

  it("a failed refresh after success keeps the last state but marks it stale", () => {
    const v = deriveConnectionView({ health: health(), loading: false, requestError: "timeout" });
    expect(v.state).toBe("CONNECTED");
    expect(v.stale).toBe(true);
    expect(
      deriveConnectionView({
        health: health({ discovery_stale: true }),
        loading: false,
        requestError: null,
      }).stale
    ).toBe(true);
    expect(deriveConnectionView({ health: health(), loading: false, requestError: null }).stale).toBe(
      false
    );
  });

  it("environment comes from the workspace, never a free default", () => {
    expect(environmentLabel("development")).toBe("Development");
    expect(environmentLabel("production")).toBe("Production");
    expect(environmentLabel(null)).toBe("-");
    expect(
      deriveConnectionView({ health: health(), loading: false, requestError: null }).environment
    ).toBe("development");
  });

  it("inventory counts: '-' when unknown, real zero only when discovery succeeded", () => {
    expect(inventoryCount(null, "app")).toBeNull();
    expect(inventoryCount(health(), "app")).toBe(3);
    expect(inventoryCount(health(), "pipeline")).toBe(0);
    expect(
      inventoryCount(
        health({ status: "connection_error", last_discovery_at: null, last_verified_at: null }),
        "app"
      )
    ).toBeNull();
  });

  it("refresh controller is single-flight and tracks staleness", async () => {
    let t = 1_000;
    let calls = 0;
    let release: () => void = () => {};
    const gate = new Promise<void>((r) => {
      release = r;
    });
    const c = createRefreshController(
      async () => {
        calls++;
        await gate;
      },
      { staleAfterMs: 5_000, now: () => t }
    );
    const first = c.run();
    expect(await c.run()).toBe(false); // overlapping call skipped
    expect(c.status().inFlight).toBe(true);
    release();
    expect(await first).toBe(true);
    expect(calls).toBe(1);
    expect(c.status().lastSuccessAt).toBe(1_000);
    expect(c.status().stale).toBe(false);
    t = 20_000;
    expect(c.status().stale).toBe(true); // too old is stale, not "current"
  });

  it("failed refresh records the error, keeps last success, and recovers", async () => {
    let t = 100;
    let fail = false;
    const c = createRefreshController(
      async () => {
        if (fail) throw new Error("boom");
      },
      { staleAfterMs: 60_000, now: () => t }
    );
    expect(await c.run()).toBe(true);
    fail = true;
    t = 200;
    expect(await c.run()).toBe(false);
    const s = c.status();
    expect(s.lastError).toBe("boom");
    expect(s.lastSuccessAt).toBe(100);
    expect(s.lastAttemptAt).toBe(200);
    expect(s.stale).toBe(true);
    fail = false;
    t = 300;
    expect(await c.run()).toBe(true);
    expect(c.status().stale).toBe(false);
    expect(c.status().lastSuccessAt).toBe(300);
  });

  it("formatUpdatedAt is deterministic UTC and '-' when unknown", () => {
    expect(formatUpdatedAt(null)).toBe("-");
    expect(formatUpdatedAt(Date.UTC(2026, 10, 13, 5, 0, 0))).toBe("2026-11-13 05:00:00 UTC");
  });

  it("no component hardcodes a workspace, environment or mock connection", () => {
    const read = (f: string) => fs.readFileSync(path.join(SRC, f), "utf-8");
    const finops = read("components/FinOpsCommandCenterView.tsx");
    expect(finops.includes('useState<string>("Production")'), "environment must come from the workspace").toBe(false);
    expect(finops.includes("Fallback local formula")).toBe(false);
    const connect = read("components/ConnectCloudView.tsx");
    for (const s of [
      "f718c261-ab85-49fd-907e-99c022cc2aeb",
      "98 Resources discovered",
      "verified offline mode",
    ]) {
      expect(connect.includes(s), `ConnectCloudView still contains fabricated data: ${s}`).toBe(
        false
      );
    }
    const config = read("components/ConfigurationView.tsx");
    for (const s of [
      "adb-lakehouse-eastus",
      "Fabric FinOps Lakehouse Analytics",
      "rg-finops-eastus",
    ]) {
      expect(config.includes(s), `ConfigurationView still contains fabricated data: ${s}`).toBe(
        false
      );
    }
    for (const pageFile of ["pages/ConnectionsPage.tsx", "pages/ConfigurationPage.tsx", "context/ActiveCloudContext.tsx"]) {
      const page = read(pageFile);
      expect(page.includes('environment: "Production"')).toBe(false);
      expect(page.includes("source_availability")).toBe(false);
    }
  });
});
