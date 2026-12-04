/**
 * Phase U6.1 browser acceptance: Home retired, landing cleanup, account selection -> Configuration,
 * deep links/back-forward. System Chrome; read-only; no paid or external calls.
 * Usage: E2E_BASE_URL=http://localhost:3000 node e2e/u61-navigation.acceptance.mjs
 */
import { chromium } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const BASE = process.env.E2E_BASE_URL || "http://localhost:3000";
const OUT = path.join(path.dirname(fileURLToPath(import.meta.url)), "artifacts");
fs.mkdirSync(OUT, { recursive: true });
const results = [];
const check = (name, ok, detail = "") => {
  results.push({ name, ok: Boolean(ok), detail });
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  - " + detail : ""}`);
};

const browser = await chromium.launch({ channel: "chrome", headless: true });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
const bad = [];
page.on("response", (r) => { if (r.status() >= 500) bad.push(`${r.status()} ${r.url()}`); });
page.on("pageerror", (e) => bad.push(`pageerror ${e.message}`));

await page.goto(`${BASE}/?view=connections`, { waitUntil: "networkidle" });
await page.waitForSelector("text=Cloud Connection Management", { timeout: 60000 });
const body = async () => (await page.locator("body").innerText());
let t = await body();
check("landing: description removed", !t.includes("Connect your cloud account first"));
check("landing: policy banner removed", !t.includes("Zero-Execution Policy:") && !t.includes("100% Read-Only Protected"));
check("landing: service-integration block removed", !/Available Service Integrations|Services Configured|Standard Resource Manager/i.test(t));
check("landing: Add New Connection preserved", t.includes("Add New Connection"));
check("landing: Select Account / Configured Scope action present", /Select Account|Configured Scope/.test(t));
await page.screenshot({ path: path.join(OUT, "u61_connections_desktop.png"), fullPage: false });

const homeNav = await page.getByRole("button", { name: /^Home$/ }).count();
check("sidebar: no Home item", homeNav === 0);

// Select the AWS account (or the first card) -> Configuration
const awsCard = page.locator("div.rounded-2xl", { hasText: "435305479688" }).first();
const pick = (await awsCard.count()) ? awsCard : page.locator("div.rounded-2xl", { hasText: /Select Account|Configured Scope/ }).first();
await pick.getByRole("button", { name: /Select Account|Configured Scope/ }).click();
await page.waitForSelector("text=Continue to Monitoring", { timeout: 60000 });
check("select account opens Configuration", /view=configuration/.test(page.url()) || (await body()).includes("Save Configuration"), page.url());
check("configuration: Continue to Monitoring present, Continue to Home absent", (await body()).includes("Continue to Monitoring") && !(await body()).includes("Continue to Home"));
await page.screenshot({ path: path.join(OUT, "u61_configuration_desktop.png"), fullPage: false });

// retired routes
for (const v of ["home", "dashboard", "aws"]) {
  await page.goto(`${BASE}/?view=${v}`, { waitUntil: "networkidle" });
  await page.waitForTimeout(800);
  check(`legacy ?view=${v} redirects to Configuration`, /view=configuration/.test(page.url()) || (await body()).includes("Save Configuration"), page.url());
}
// deep link + refresh keeps place
await page.goto(`${BASE}/?view=monitoring&tab=tokens`, { waitUntil: "networkidle" });
await page.waitForTimeout(800);
check("deep link to monitoring/tokens kept", /view=monitoring/.test(page.url()) && /tab=tokens/.test(page.url()), page.url());
await page.reload({ waitUntil: "networkidle" });
await page.waitForTimeout(800);
check("refresh keeps monitoring view (not forced to Configuration)", /view=monitoring/.test(page.url()), page.url());
t = await body();
check("monitoring: verbose description removed", !t.includes("Continuous multi-cloud telemetry") && !t.includes("Centralized Infrastructure Monitoring"));
await page.screenshot({ path: path.join(OUT, "u61_monitoring_tokens_desktop.png"), fullPage: false });

// back/forward
await page.goto(`${BASE}/?view=configuration`, { waitUntil: "networkidle" });
await page.waitForTimeout(500);
await page.goBack();
await page.waitForTimeout(800);
check("browser back returns to previous view", /view=monitoring/.test(page.url()), page.url());

// mobile
await page.setViewportSize({ width: 390, height: 844 });
// A selected connection is now restored on reload, so clear the tab session to see the landing page.
await page.evaluate(() => sessionStorage.clear());
await page.goto(`${BASE}/?view=connections`, { waitUntil: "networkidle" });
await page.waitForSelector("text=Cloud Connection Management", { timeout: 60000 });
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
check("mobile: no horizontal overflow on connections", overflow <= 1, `overflow=${overflow}px`);
await page.screenshot({ path: path.join(OUT, "u61_connections_mobile.png"), fullPage: false });

check("no page errors / 5xx", bad.length === 0, bad.slice(0, 3).join(" | "));
await browser.close();
const failed = results.filter((r) => !r.ok).length;
fs.writeFileSync(path.join(OUT, "u61_acceptance_results.json"), JSON.stringify(results, null, 2));
console.log(`\n${results.length - failed}/${results.length} checks passed.`);
process.exit(failed ? 1 : 0);
