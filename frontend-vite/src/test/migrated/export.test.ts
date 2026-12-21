import { describe, it, expect } from "vitest";
import { generatePdfDocument, type FinOpsReportData } from "../../lib/pdfGenerator";
import {
  generateCsvString,
  escapeCsvCell,
  type CsvColumn,
} from "../../lib/csvGenerator";

describe("Compliant Binary PDF & RFC 4180 CSV Export", () => {
  it("PDF Export: generatePdfDocument generates spec-compliant %PDF-1.4 binary", () => {
    const reportData: FinOpsReportData = {
      title: "Bizmetric FinOps Command Center Report",
      reportType: "Executive Cost Snapshot",
      scopeId: "adb-642006393507276",
      generatedAt: "Nov 8, 2026 12:41 UTC",
      currency: "USD",
      kpis: [
        { label: "Total Net Spend", value: "$176,840" },
        { label: "Total DBU Consumed", value: "88,420 DBU" },
        { label: "Identified Inactive Warehouses", value: "1 Stopped" },
      ],
      summaryRows: [
        ["Target Cloud Scope", "adb-642006393507276"],
        ["Compliance Audit", "ISO 27001 & SOC-2 Type II Read-Only Telemetry"],
      ],
    };

    const pdfBytes = generatePdfDocument(reportData);
    expect(pdfBytes instanceof Uint8Array, "Must return Uint8Array binary").toBe(true);
    expect(pdfBytes.length, "PDF must have non-trivial size").toBeGreaterThan(500);

    const pdfString = Buffer.from(pdfBytes).toString("latin1");

    expect(pdfString.startsWith("%PDF-1.4\n"), "Must start with %PDF-1.4 header").toBe(true);
    expect(pdfString.includes("%\xE2\xE3\xCF\xD3\n"), "Must include binary comment marker").toBe(
      true
    );
    expect(
      pdfString.includes("1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>"),
      "Must have /Catalog"
    ).toBe(true);
    expect(
      pdfString.includes("2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>"),
      "Must have /Pages"
    ).toBe(true);
    expect(pdfString.includes("/Type /Page /Parent 2 0 R"), "Must have /Page").toBe(true);
    expect(pdfString.includes("stream\n"), "Must have content stream").toBe(true);
    expect(pdfString.includes("endstream\n"), "Must have endstream").toBe(true);

    expect(
      pdfString.includes("BIZMETRIC FINOPS COMMAND CENTER REPORT"),
      "Must embed report title"
    ).toBe(true);
    expect(pdfString.includes("adb-642006393507276"), "Must embed scope ID").toBe(true);
    expect(pdfString.includes("Total Net Spend"), "Must embed KPI labels").toBe(true);

    expect(pdfString.includes("xref\n0 7\n"), "Must contain xref table with 7 objects").toBe(true);
    expect(
      pdfString.includes("trailer\n<< /Size 7 /Root 1 0 R >>"),
      "Must contain trailer pointing to Root 1 0 R"
    ).toBe(true);
    expect(pdfString.includes("startxref\n"), "Must contain startxref pointer").toBe(true);
    expect(pdfString.endsWith("%%EOF\n"), "Must terminate with %%EOF marker").toBe(true);
  });

  it("CSV Export: escapeCsvCell complies with RFC 4180 rules", () => {
    expect(escapeCsvCell("AzureDatabricks")).toBe("AzureDatabricks");
    expect(escapeCsvCell("Compute, Storage")).toBe('"Compute, Storage"');
    expect(escapeCsvCell('Serverless "Starter" Warehouse')).toBe(
      '"Serverless ""Starter"" Warehouse"'
    );
    expect(escapeCsvCell("Line 1\nLine 2")).toBe('"Line 1\nLine 2"');
    expect(escapeCsvCell(1234.56)).toBe("1234.56");
    expect(escapeCsvCell(null)).toBe("");
    expect(escapeCsvCell(undefined)).toBe("");
  });

  it("CSV Export: generateCsvString formats rows with headers and comments", () => {
    interface BillingItem {
      sku: string;
      quantity: number;
      amount: number;
    }

    const items: BillingItem[] = [
      { sku: "Standard_D4ds_v5", quantity: 120, amount: 240.5 },
      { sku: "Premium Storage, LRS", quantity: 500, amount: 75.0 },
    ];

    const columns: CsvColumn<BillingItem>[] = [
      { header: "SKU Name", accessor: (r) => r.sku },
      { header: "Quantity", accessor: (r) => r.quantity },
      { header: "Amount ($)", accessor: (r) => r.amount },
    ];

    const metadata = [
      "Scope: adb-642006393507276",
      "Generated: Nov 8, 2026 12:41 UTC",
    ];

    const csv = generateCsvString(items, columns, metadata);

    expect(csv.includes("# Scope: adb-642006393507276\r\n"), "Must include metadata comment").toBe(
      true
    );
    expect(csv.includes("SKU Name,Quantity,Amount ($)\r\n"), "Must include CSV header").toBe(true);
    expect(csv.includes("Standard_D4ds_v5,120,240.5\r\n"), "Must include unquoted row").toBe(true);
    expect(
      csv.includes('"Premium Storage, LRS",500,75'),
      "Must include properly quoted row with comma"
    ).toBe(true);
  });
});
