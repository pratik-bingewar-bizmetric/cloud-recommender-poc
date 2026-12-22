import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  costBasisLabel,
  isInvoicedBasis,
  normalizePricePage,
  normalizeUsagePage,
} from "../../lib/billing";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const rec = { record_id: "r1" } as never;
const price = { sku_name: "S" } as never;

describe("Billing Contract", () => {
  it("usage: paginated envelope passes through unchanged", () => {
    const page = normalizeUsagePage({ total: 7, offset: 5, limit: 2, records: [rec, rec] });
    expect([page.total, page.offset, page.limit, page.records.length]).toEqual([7, 5, 2, 2]);
  });

  it("usage: legacy bare list is wrapped without breaking consumers", () => {
    const page = normalizeUsagePage([rec, rec, rec], 0, 50);
    expect([page.total, page.offset, page.limit, page.records.length]).toEqual([3, 0, 50, 3]);
  });

  it("usage: malformed or empty payloads degrade to an empty page, never throw", () => {
    for (const bad of [null, undefined, {}, { records: "x" }, 42]) {
      const page = normalizeUsagePage(bad);
      expect(page.records.length).toBe(0);
      expect(page.total).toBe(0);
    }
  });

  it("pricing: envelope and bare list are both accepted", () => {
    expect(normalizePricePage({ total: 9, records: [price] }).total).toBe(9);
    expect(normalizePricePage([price, price]).total).toBe(2);
    expect(normalizePricePage(null).records.length).toBe(0);
  });

  it("cost basis: only AZURE_INVOICED reads as billed; unknown never does", () => {
    expect(costBasisLabel("LIST_PRICE_ESTIMATE")).toBe("Estimated at list price");
    expect(costBasisLabel("AZURE_INVOICED")).toBe("Billed (Azure)");
    expect(/billed/i.test(costBasisLabel("METERED_USAGE"))).toBe(false);
    expect(/billed/i.test(costBasisLabel(undefined))).toBe(false);
    expect(/billed/i.test(costBasisLabel("SOMETHING_ELSE"))).toBe(false);
    expect(isInvoicedBasis("LIST_PRICE_ESTIMATE")).toBe(false);
    expect(isInvoicedBasis("AZURE_INVOICED")).toBe(true);
  });

  it("api.ts requests the envelope and normalizes the response", () => {
    const src = fs.readFileSync(path.join(SRC, "lib/api.ts"), "utf8");
    expect(src.includes('params.append("envelope", "true")')).toBe(true);
    expect(src.includes("normalizeUsagePage(")).toBe(true);
    expect(src.includes("normalizePricePage(")).toBe(true);
  });
});
