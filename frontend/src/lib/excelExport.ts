/**
 * Reusable Spreadsheet Export Utility (U6.10).
 *
 * Exports persisted recommendations, waste findings, technical debt, and
 * Databricks optimizations to Excel-compatible SpreadsheetML (.xls) without
 * external dependencies or any paid API / LLM calls. Sanitizes formula
 * injection (=, +, -, @, tab, CR) on every cell.
 */

export interface ExcelRecommendationRow {
  provider: string;
  scope: string;
  resource_identity: string;
  category: string;
  priority: string;
  confidence: string;
  current_configuration: string;
  observed_evidence: string;
  recommended_changes: string;
  estimated_savings: string | number | null;
  currency: string;
  savings_assumptions: string;
  risks: string;
  implementation_steps: string;
  data_source: string;
  recommendation_timestamp: string;
  availability_status: string;
}

const FORMULA_PREFIX = /^[=+\-@\t\r]/;

export function sanitizeSpreadsheetCell(value: unknown): string {
  if (value === null || value === undefined) return "NULL";
  const str = String(value);
  return FORMULA_PREFIX.test(str) ? `'${str}` : str;
}

function escapeXml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

const HEADERS = [
  "Provider",
  "Account / Subscription / Workspace",
  "Resource Identity",
  "Recommendation Category",
  "Priority",
  "Confidence",
  "Current Configuration",
  "Observed Evidence",
  "Recommended Changes",
  "Estimated Savings",
  "Currency",
  "Savings Assumptions",
  "Risks",
  "Implementation Steps",
  "Data Source",
  "Recommendation Timestamp",
  "Availability Status",
];

export function buildExcelXml(rows: ExcelRecommendationRow[], sheetName = "Recommendations"): string {
  const xmlRows = [
    HEADERS.map(
      (h) => `<Cell ss:StyleID="Header"><Data ss:Type="String">${escapeXml(h)}</Data></Cell>`
    ).join(""),
    ...rows.map((r) => {
      const vals = [
        r.provider,
        r.scope,
        r.resource_identity,
        r.category,
        r.priority,
        r.confidence,
        r.current_configuration,
        r.observed_evidence,
        r.recommended_changes,
        r.estimated_savings ?? "NULL",
        r.currency || "USD",
        r.savings_assumptions,
        r.risks,
        r.implementation_steps,
        r.data_source,
        r.recommendation_timestamp,
        r.availability_status,
      ];
      return vals
        .map((v) => `<Cell><Data ss:Type="String">${escapeXml(sanitizeSpreadsheetCell(v))}</Data></Cell>`)
        .join("");
    }),
  ];

  return `<?xml version="1.0" encoding="UTF-8"?>
<?mso-application progid="Excel.Sheet"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
 xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
 <Styles>
  <Style ss:ID="Header"><Font ss:Bold="1"/></Style>
 </Styles>
 <Worksheet ss:Name="${escapeXml(sheetName.slice(0, 31))}">
  <Table>
   ${xmlRows.map((c) => `<Row>${c}</Row>`).join("\n   ")}
  </Table>
 </Worksheet>
</Workbook>`;
}

export function downloadRecommendationsExcel(
  rows: ExcelRecommendationRow[],
  filenamePrefix: string,
  sheetName = "Recommendations"
): void {
  if (typeof window === "undefined" || typeof document === "undefined") return;
  const xml = buildExcelXml(rows, sheetName);
  const blob = new Blob([xml], { type: "application/vnd.ms-excel;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const stamp = new Date().toISOString().slice(0, 10);
  a.href = url;
  a.download = `${filenamePrefix}-${stamp}.xls`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

