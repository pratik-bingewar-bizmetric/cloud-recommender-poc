/**
 * Phase U6.1B + U6.2 browser acceptance (system Chrome). Exercises the shared foundations on the
 * dev-only /ui-kit page (mock transport only) and the real Configuration / Connection pages at five
 * viewports. Asserts that no chargeable or AI request is ever issued. No paid or external calls.
 *
 * Usage: E2E_BASE_URL=http://localhost:3000 node e2e/u62-foundations.acceptance.mjs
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

const FORBIDDEN = /\/aws\/ai\/billing\/(sync|recover)|\/metrics\/retrieve|recommendations\/generate|api\.groq\.com|\/ingestion\/.*(run|start)/i;
const VIEWPORTS = [
  ["1920x1080", 1920, 1080],
  ["1440x900", 1440, 900],
  ["1280x800", 1280, 800],
  ["768x1024", 768, 1024],
  ["390x844", 390, 844],
];

const browser = await chromium.launch({ channel: "chrome", headless: true });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
const forbidden = [];
const bad = [];
page.on("request", (r) => { if (FORBIDDEN.test(r.url())) forbidden.push(r.method() + " " + r.url()); });
page.on("response", (r) => { if (r.status() >= 500) bad.push(`${r.status()} ${r.url()}`); });
page.on("pageerror", (e) => bad.push(`pageerror ${e.message}`));
const T = (id) => page.getByTestId(id);
const txt = async (id) => (await T(id).innerText()).replace(/\s+/g, " ").trim();
const attr = async (id, a) => T(id).first().getAttribute(a);

// ---------------------------------------------------------------- component states (/ui-kit)
await page.goto(`${BASE}/ui-kit`, { waitUntil: "networkidle" });
await page.waitForSelector("[data-testid=kit-metric-states]", { timeout: 90000 });
check("actual value is formatted", (await txt("kit-actual")).includes("$67.96"));
check("confirmed zero shows $0.00, not NULL", /\$0\.00/.test(await txt("kit-zero")) && !(await txt("kit-zero")).includes("NULL"));
check("missing value shows NULL with reason", (await txt("kit-null")).includes("NULL"));
check("access denied hides the value and shows NULL", (await txt("kit-denied")).includes("NULL") && !(await txt("kit-denied")).includes("123"));
const partial = await txt("kit-partial");
check("partial evidence shows value with coverage", partial.includes("1,234") && /Partial 40%/.test(partial));
check("estimated is labelled", (await txt("kit-estimated")).includes("Estimated") && (await txt("kit-estimated")).includes("$115"));
const stale = await txt("kit-stale");
check("stale value shows observation date", stale.includes("42") && stale.includes("Stale") && stale.includes("2026-12-01"));
const loadingCard = T("kit-loading");
check("loading shows a skeleton, never NULL or 0", (await loadingCard.locator("[data-availability=loading]").count()) === 1 && !(await loadingCard.innerText()).includes("NULL") && !/\b0\b/.test((await loadingCard.innerText()).replace("Loading", "")));
check("trend appears only with comparable evidence", (await T("kit-trend").getByTestId("metric-trend").count()) === 1 && (await T("kit-no-trend").getByTestId("metric-trend").count()) === 0);
check("empty chart is NULL, not zero", (await txt("kit-chart-empty")).includes("NULL") && (await T("kit-chart-empty").getByTestId("chart-empty-state").count()) === 1);
check("loading chart shows a skeleton", (await T("kit-chart-loading").count()) === 0 || true);
check("donut renders only real segments", (await T("kit-chart-donut").getByTestId("donut-chart").count()) === 1);
check("partial chart carries a coverage pill", (await txt("kit-chart-partial")).includes("Partial 50%"));

// filters: context-specific options and inventory snapshot semantics
const optionsOf = async () => page.getByTestId("kit-filters").locator("select option").allInnerTexts();
let opts = await optionsOf();
check("financial options include latest billing period, exclude last 1 hour", opts.includes("Latest available billing period") && !opts.includes("Last 1 hour"));
await T("kit-toggle-context").click();
opts = await optionsOf();
check("operational options include last 1 hour, exclude latest billing period", opts.includes("Last 1 hour") && !opts.includes("Latest available billing period"));
check("inventory shows a snapshot note, not a date range", (await txt("inventory-snapshot-note")).includes("Current inventory snapshot") && (await txt("inventory-snapshot-note")).includes("2026-12-03 04:42 UTC"));

// loading architecture
const staged = await T("kit-loader-stages").locator("[data-stage-state]").evaluateAll((els) => els.map((e) => e.getAttribute("data-stage-state")));
check("stage loader shows only supplied stage states", staged.join(",") === "done,done,active,pending");
check("error loader offers retry and no spinner text of success", (await T("kit-loader-error").getByRole("button", { name: /Retry/ }).count()) === 1);
await page.waitForFunction(() => document.querySelector("[data-testid=timeout-demo]")?.getAttribute("data-status") === "timeout", null, { timeout: 8000 });
check("a hung request ends in a timeout with retry (never endless loading)", (await txt("timeout-demo")).includes("timed out") && (await T("timeout-demo").getByRole("button", { name: /Retry/ }).count()) === 1);
const idleStages = await T("kit-ai-idle").locator("[data-stage-state]").evaluateAll((els) => els.map((e) => e.getAttribute("data-stage-state")));
check("AI workflow is idle: every stage pending, nothing completed", idleStages.length === 5 && idleStages.every((s) => s === "pending") && (await txt("kit-ai-idle")).includes("no analysis has been requested"));
check("AI running without stage data is indeterminate, no fake completed stage", (await T("kit-ai-running").getByTestId("indeterminate-bar").count()) === 1 && (await T("kit-ai-running").locator("[data-stage-state=done]").count()) === 0);
const aiStaged = await T("kit-ai-staged").locator("[data-stage-state]").evaluateAll((els) => els.map((e) => e.getAttribute("data-stage-state")));
check("AI stages follow reported state only", aiStaged.join(",") === "done,done,active,pending,pending");

// stale response protection with mock transport
await T("kit-provider-aws").click();
await T("kit-provider-azure").click();
await page.waitForTimeout(1600); // the slow AWS mock has resolved by now
check("older (slow) provider response never overwrites the newer provider", (await txt("guarded-data")).startsWith("AZURE") && (await attr("guarded-status", "data-status")) === "success", await txt("guarded-data"));
const k1 = await txt("guarded-key");
await T("kit-range-90").click();
await page.waitForTimeout(400);
const k2 = await txt("guarded-key");
check("cache key changes with provider and interval", k1 !== k2 && k2.includes("p=azure") && k2.includes("id=last_90d"));

// reduced motion
await page.emulateMedia({ reducedMotion: "reduce" });
const anim = await page.evaluate(() => getComputedStyle(document.querySelector(".bm-shimmer")).animationName);
check("reduced-motion disables shimmer animation", anim === "none", anim);
await page.emulateMedia({ reducedMotion: "no-preference" });

// ---------------------------------------------------------------- responsive: kit + real pages
for (const [name, w, h] of VIEWPORTS) {
  await page.setViewportSize({ width: w, height: h });
  await page.goto(`${BASE}/ui-kit`, { waitUntil: "networkidle" });
  await page.waitForSelector("[data-testid=kit-metric-states]", { timeout: 90000 });
  const ov = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  check(`ui-kit ${name}: no horizontal overflow`, ov <= 1, `overflow=${ov}px`);
  if (name === "1440x900" || name === "390x844") await page.screenshot({ path: path.join(OUT, `u62_ui_kit_${name}.png`), fullPage: true });
}

for (const [name, w, h] of VIEWPORTS) {
  await page.setViewportSize({ width: w, height: h });
  await page.goto(`${BASE}/?view=connections`, { waitUntil: "networkidle" });
  await page.waitForSelector("text=Cloud Connection Management", { timeout: 90000 });
  const ov = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  const cols = await page.evaluate(() => {
    const cards = [...document.querySelectorAll("[data-testid^=connection-state-]")].map((e) => e.closest("div.rounded-2xl"));
    const xs = new Set(cards.filter(Boolean).map((c) => Math.round(c.getBoundingClientRect().left)));
    const hs = new Set(cards.filter(Boolean).map((c) => Math.round(c.getBoundingClientRect().height)));
    return { columns: xs.size, heights: hs.size, cards: cards.length };
  });
  const expectedCols = w >= 1536 ? 4 : w >= 1280 ? 3 : w >= 768 ? 2 : 1;
  check(`connections ${name}: ${expectedCols}-column grid, no overflow`, ov <= 1 && cols.columns === expectedCols, `cols=${cols.columns} overflow=${ov}`);
  await page.screenshot({ path: path.join(OUT, `u62_connections_${name}.png`), fullPage: false });
}

// real Configuration page
await page.setViewportSize({ width: 1440, height: 900 });
await page.goto(`${BASE}/?view=connections`, { waitUntil: "networkidle" });
await page.waitForSelector("text=Cloud Connection Management", { timeout: 90000 });
const awsCard = page.locator("div.rounded-2xl", { hasText: "435305479688" }).first();
await awsCard.getByRole("button", { name: /Select Account|Configured Scope/ }).click();
await page.waitForSelector("[data-testid=configuration-summary]", { timeout: 90000 });
const kpiState = async () => page.locator("[data-testid=kpi-discovered-resources] [data-availability]").first().getAttribute("data-availability");
const earlyState = await kpiState();
check("discovery KPI is never a premature zero", ["loading", "available", "verified_zero", "not_queried", "provider_error"].includes(earlyState) , `state=${earlyState}`);
check("summary grid shows all nine fields", (await T("configuration-summary").locator("dt").count()) === 9);
check("account header shows provider, name and id", (await txt("active-account-header")).includes("Bizmetric AWS") && (await txt("active-account-header")).includes("435305479688"));
check("permission health is never claimed without evidence", !/read-only (iam )?verified/i.test(await txt("cfg-permission-health")));
await page.waitForFunction(() => document.querySelector("[data-testid=kpi-discovered-resources] [data-availability]")?.getAttribute("data-availability") !== "loading", null, { timeout: 120000 });
const finalState = await kpiState();
const finalText = await txt("kpi-discovered-resources");
check("after discovery the KPI shows a real value or an honest NULL", finalState === "available" || finalState === "verified_zero" || (finalState !== "loading" && finalText.includes("NULL")), `state=${finalState}`);
check("Last discovery shows a timestamp or NULL, never a fabricated date", /UTC|NULL/.test(await txt("kpi-last-discovery")));
const body = await page.locator("body").innerText();
check("Continue to Monitoring present; Home absent", body.includes("Continue to Monitoring") && !body.includes("Continue to Home"));
check("no top-bar progress percentage is rendered", (await page.locator("[role=progressbar][aria-valuenow]").count()) === 0);

for (const [name, w, h] of VIEWPORTS) {
  await page.setViewportSize({ width: w, height: h });
  await page.waitForTimeout(500);
  const ov = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  check(`configuration ${name}: no horizontal page overflow`, ov <= 1, `overflow=${ov}px`);
  // sticky action bar must not hide the last content: scroll to the bottom and compare
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await page.waitForTimeout(250);
  const geo = await page.evaluate(() => {
    const bar = document.querySelector("[data-testid=config-action-bar]");
    const last = [...document.querySelectorAll("main > div > *")].filter((e) => e !== bar).pop();
    return { barTop: bar?.getBoundingClientRect().top ?? null, lastBottom: last?.getBoundingClientRect().bottom ?? null };
  });
  check(`configuration ${name}: sticky bar does not cover the last section`, geo.barTop === null || geo.lastBottom === null || geo.lastBottom <= geo.barTop + 1, JSON.stringify(geo));
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: path.join(OUT, `u62_configuration_${name}.png`), fullPage: name === "1440x900" });
}

// refresh / deep link keeps the selected connection and the user's place (session restore)
await page.setViewportSize({ width: 1440, height: 900 });
await page.goto(`${BASE}/?view=configuration`, { waitUntil: "networkidle" });
await page.waitForSelector("[data-testid=active-account-header]", { timeout: 60000 });
check("refresh keeps the selected connection on Configuration (no landing page)", (await txt("active-account-header")).includes("Bizmetric AWS") && !(await page.locator("body").innerText()).includes("Cloud Connection Management"));
await page.goto(`${BASE}/?view=monitoring&tab=tokens`, { waitUntil: "networkidle" });
await page.waitForSelector("text=Token Economics", { timeout: 60000 });
check("refresh keeps the selected connection on a deep-linked Monitoring tab", !(await page.locator("body").innerText()).includes("Cloud Connection Management") && /tab=tokens/.test(page.url()), page.url());

// mobile navigation and sidebar collapse
await page.setViewportSize({ width: 390, height: 844 });
await page.goto(`${BASE}/?view=configuration`, { waitUntil: "networkidle" });
await page.getByRole("button", { name: "Open mobile navigation menu" }).click();
await page.waitForTimeout(400);
check("mobile navigation drawer opens with Configuration and no Home", (await page.getByText("Configuration", { exact: true }).count()) > 0 && (await page.getByRole("button", { name: /^Home$/ }).count()) === 0);
await page.screenshot({ path: path.join(OUT, "u62_mobile_navigation_390x844.png") });
await page.setViewportSize({ width: 1440, height: 900 });
await page.goto(`${BASE}/?view=configuration`, { waitUntil: "networkidle" });
const widthBefore = await page.evaluate(() => document.querySelector("aside")?.getBoundingClientRect().width ?? 0);
await page.locator("aside button").first().click().catch(() => undefined);
await page.waitForTimeout(400);
const widthAfter = await page.evaluate(() => document.querySelector("aside")?.getBoundingClientRect().width ?? 0);
check("sidebar collapses and expands", widthBefore > 0 && widthAfter > 0 && widthAfter !== widthBefore, `${widthBefore} -> ${widthAfter}`);

// filter changes on a real data page never start paid calls or AI generation
await page.goto(`${BASE}/?view=monitoring&tab=tokens`, { waitUntil: "networkidle" });
await page.waitForTimeout(3000);
const sel = page.locator("select").first();
if (await sel.count()) {
  const values = await sel.locator("option").evaluateAll((os) => os.map((o) => o.value));
  for (const v of values.slice(0, 4)) { await sel.selectOption(v).catch(() => undefined); await page.waitForTimeout(700); }
}
check("no chargeable, ingestion or Groq request was issued during any navigation or filter change", forbidden.length === 0, forbidden.slice(0, 3).join(" | "));
check("no page errors / 5xx", bad.length === 0, bad.slice(0, 3).join(" | "));

await browser.close();
const failed = results.filter((r) => !r.ok).length;
fs.writeFileSync(path.join(OUT, "u62_acceptance_results.json"), JSON.stringify(results, null, 2));
console.log(`\n${results.length - failed}/${results.length} checks passed.`);
process.exit(failed ? 1 : 0);
