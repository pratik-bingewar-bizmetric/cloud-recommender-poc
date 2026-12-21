import { describe, it, expect } from "vitest";
import { buildExcelXml, sanitizeSpreadsheetCell } from "../../lib/excelExport";

describe("Phase 6.10 Excel Export", () => {
  it("sanitizes formula injection and preserves NULL savings", () => {
    expect(sanitizeSpreadsheetCell("=CMD|'/C calc'!A0")).toBe("'=CMD|'/C calc'!A0");
    expect(sanitizeSpreadsheetCell("+SUM(A1:A2)")).toBe("'+SUM(A1:A2)");
    expect(sanitizeSpreadsheetCell("-10")).toBe("'-10");
    expect(sanitizeSpreadsheetCell("@import")).toBe("'@import");
    expect(sanitizeSpreadsheetCell(null)).toBe("NULL");

    const xml = buildExcelXml([
      {
        provider: "AWS",
        scope: "435305479688",
        resource_identity: "Claude Opus 5",
        category: "caching",
        priority: "high",
        confidence: "medium",
        current_configuration: "$32.51/mo",
        observed_evidence: "Sep 2026 Cost Explorer",
        recommended_changes: "Optimize cache read reuse",
        estimated_savings: 4.88,
        currency: "USD",
        savings_assumptions: "15% reduction scenario",
        risks: "Low",
        implementation_steps: "Review cache TTL",
        data_source: "Groq (openai/gpt-oss-120b)",
        recommendation_timestamp: "2026-12-04T00:00:00Z",
        availability_status: "proposed",
      },
    ]);
    expect(xml.includes("<Workbook")).toBe(true);
    expect(xml.includes("Claude Opus 5")).toBe(true);
    expect(xml.includes("4.88")).toBe(true);
  });
});
