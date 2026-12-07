import test from "node:test";
import assert from "node:assert/strict";
import { buildExcelXml, sanitizeSpreadsheetCell } from "../src/lib/excelExport";

test("Excel export sanitizes formula injection and preserves NULL savings", () => {
  assert.equal(sanitizeSpreadsheetCell("=CMD|'/C calc'!A0"), "'=CMD|'/C calc'!A0");
  assert.equal(sanitizeSpreadsheetCell("+SUM(A1:A2)"), "'+SUM(A1:A2)");
  assert.equal(sanitizeSpreadsheetCell("-10"), "'-10");
  assert.equal(sanitizeSpreadsheetCell("@import"), "'@import");
  assert.equal(sanitizeSpreadsheetCell(null), "NULL");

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
  assert.ok(xml.includes("<Workbook"));
  assert.ok(xml.includes("Claude Opus 5"));
  assert.ok(xml.includes("4.88"));
});

