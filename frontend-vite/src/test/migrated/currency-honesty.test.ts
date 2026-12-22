import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  currencyColumnName,
  formatSourceMoney,
  singleCurrency,
  sourceCurrencyLabel,
  sourceCurrencyOf,
} from "../../lib/billing";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

const summary = (currency: string | null, per: Array<[string, number]> = []) => ({
  currency,
  spend_by_currency: per.map(([c, spend]) => ({ currency: c, spend })),
});

describe("Currency Honesty", () => {
  it("USD: dollar symbol only when the billed currency is USD", () => {
    const usd = sourceCurrencyOf(summary("USD", [["USD", 10]]));
    expect([usd.code, usd.mixed]).toEqual(["USD", false]);
    expect(formatSourceMoney(1234.5, usd)).toBe("$1,234.50");
  });

  it("non-USD: amount keeps its own currency code and is never shown with $ or converted", () => {
    const eur = sourceCurrencyOf(summary("EUR", [["EUR", 20]]));
    expect(formatSourceMoney(1234.5, eur)).toBe("1,234.50 EUR");
    expect(formatSourceMoney(100, singleCurrency("INR"))).toBe("100.00 INR"); // no FX applied
    expect(formatSourceMoney(50, eur).includes("$")).toBe(false);
  });

  it("mixed currencies: no amount is rendered, and the label says why", () => {
    const mixed = sourceCurrencyOf(summary(null, [["USD", 10], ["EUR", 20]]));
    expect(mixed.mixed).toBe(true);
    expect(mixed.code).toBeNull();
    expect(formatSourceMoney(30, mixed)).toBe("n/a (mixed currencies)");
    expect(sourceCurrencyLabel(mixed).includes("USD, EUR")).toBe(true);
    expect(currencyColumnName(mixed)).toBe("mixed currencies");
  });

  it("unknown currency or missing amount is a dash, never a guessed dollar value", () => {
    const unknown = sourceCurrencyOf(null);
    expect(unknown.code).toBeNull();
    expect(formatSourceMoney(10, unknown)).toBe("-");
    expect(formatSourceMoney(null, singleCurrency("USD"))).toBe("-");
    expect(formatSourceMoney(NaN, singleCurrency("USD"))).toBe("-");
    expect(currencyColumnName(unknown)).toBe("currency unknown");
  });

  it("FinOps view no longer converts or assumes USD", () => {
    const src = fs.readFileSync(
      path.join(SRC, "components/FinOpsCommandCenterView.tsx"),
      "utf8"
    );
    // no client-side FX converter, no currency picker, no hardcoded dollar formatting of amounts
    expect(src.includes("lib/currency")).toBe(false);
    expect(src.includes("selectedCurrency")).toBe(false);
    expect(src.includes("SUPPORTED_CURRENCIES")).toBe(false);
    expect(/`\$\$\{/.test(src), "hardcoded $ template literal found").toBe(false);
    expect(src.includes("Cost (USD)")).toBe(false);
    expect(src.includes("sourceCurrencyOf(billingSummary)")).toBe(true);
  });
});
