import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  dateInputToMs,
  fmtMoney,
  hasRealValue,
  kpiDisplay,
  statusLabel,
  unresolvedSections,
} from "../../lib/finopsProvenance";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

const metric = (over: Record<string, unknown>) =>
  ({
    value: null,
    formatted_value: "Awaiting billing data",
    unit: "USD",
    status: "BLOCKED_PENDING_APPROVAL",
    data_freshness: "x",
    source: "system.billing.usage",
    workspace_id: "w",
    configuration_version: 1,
    calculation_version: "v",
    coverage: 1,
    ...over,
  }) as never;

describe("FinOps Live Data & Provenance", () => {
  it("kpiDisplay never fabricates a value for blocked / unavailable metrics", () => {
    expect(kpiDisplay(metric({}))).toBe("-");
    expect(
      kpiDisplay(metric({ status: "INSUFFICIENT_HISTORY", formatted_value: "-" }))
    ).toBe("-");
    expect(kpiDisplay(undefined, { error: true })).toBe("-");
    expect(kpiDisplay(undefined, { loading: true })).toBe("…");
    expect(kpiDisplay(metric({})).includes("$0")).toBe(false);
  });

  it("hasRealValue only accepts LIVE/CALCULATED/ESTIMATED values", () => {
    expect(hasRealValue(metric({ value: 5, status: "CALCULATED" }))).toBe(true);
    expect(hasRealValue(metric({ value: 5, status: "BLOCKED_PENDING_APPROVAL" }))).toBe(false);
    expect(hasRealValue(metric({ value: null, status: "LIVE" }))).toBe(false);
  });

  it("fmtMoney treats null as unknown, never zero", () => {
    expect(fmtMoney(null)).toBe("-");
    expect(fmtMoney(undefined)).toBe("-");
    expect(fmtMoney(0)).toBe("$0");
  });

  it("statusLabel and unresolvedSections classify provenance", () => {
    expect(statusLabel("BLOCKED_PENDING_APPROVAL")).toBe("BLOCKED");
    expect(statusLabel("NOT_AUTHORIZED")).toBe("PERMISSION REQUIRED");
    const out = unresolvedSections({
      a: { classification: "LIVE", source: "s" },
      b: { classification: "CALCULATED", source: "s" },
      c: { classification: "BLOCKED_PENDING_APPROVAL", source: "s" },
    });
    expect(out.map(([k]) => k)).toEqual(["c"]);
  });

  it("dateInputToMs validates and converts date inputs", () => {
    expect(dateInputToMs("2026-11-01")).toBe(Date.UTC(2026, 10, 1));
    expect(dateInputToMs("2026-11-01", true)).toBe(Date.UTC(2026, 10, 1, 23, 59, 59, 999));
    expect(dateInputToMs("")).toBeNull();
    expect(dateInputToMs("11/01/2026")).toBeNull();
  });

  it("dashboard source contains no retired mock figures or fixtures", () => {
    const files = [
      "components/FinOpsCommandCenterView.tsx",
      "components/DatabricksWorkspaceDetailView.tsx",
      "components/shared/KpiDetailDrawer.tsx",
      "components/shared/ResourceDetailDrawer.tsx",
      "components/shared/AnomalyDetailDrawer.tsx",
    ];
    const sentinels = [
      "$176,840",
      "$42,180",
      "$284,620",
      "$319,500",
      "$300,000",
      "$24,530",
      "$108,155",
      "88,420",
      "26.7236",
      "k0qfl59u",
      "createFallbackKpi",
      "panasonic-voice-agent-prod",
      "$760 / day",
    ];
    for (const f of files) {
      const text = fs.readFileSync(path.join(SRC, f), "utf-8");
      for (const s of sentinels) {
        expect(text.includes(s), `${f} still contains retired mock value ${s}`).toBe(false);
      }
    }
  });
});
