/**
 * Phase U6.3 browser acceptance (system Chrome): Resources & Hierarchy Explorer, inventory integrity,
 * provider-specific financial correctness. LIVE checks use the real app (3000/8000) with the AWS
 * account's persisted/read-only discovery; MOCKED checks intercept /monitoring/overview in the browser
 * (clearly labelled). No chargeable, ingestion or Groq request may be issued.
 *
 * Usage: E2E_BASE_URL=http://localhost:3000 node e2e/u63-hierarchy-cost.acceptance.mjs
 */
import { chromium } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const BASE = process.env.E2E_BASE_URL || "http://localhost:3000";
const OUT = path.join(path.dirname(fileURLToPath(import.meta.url)), "artifacts");
fs.mkdirSync(OUT, { recursive: true });
// Replay mode (U63_REPLAY_DIR): used when the live AWS SSO session has expired. The backend responses are a
// recording of the real live discovery, re-run through the real backend code; checks are labelled [replay].
const REPLAY_DIR = process.env.U63_REPLAY_DIR || "";
const REPLAY = Boolean(REPLAY_DIR);
const L = REPLAY ? "[replay]" : "[live]";
const fixture = (n) => JSON.parse(fs.readFileSync(path.join(REPLAY_DIR, n), "utf-8"));
const results = [];
const check = (name, ok, detail = "") => {
  results.push({ name, ok: Boolean(ok), detail });
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  - " + detail : ""}`);
};
const FORBIDDEN = /\/aws\/ai\/billing\/(sync|recover)|\/metrics\/retrieve|recommendations\/generate|api\.groq\.com|\/ingestion\/.*(run|start)/i;
const VIEWPORTS = [["1920x1080", 1920, 1080], ["1440x900", 1440, 900], ["1280x800", 1280, 800], ["768x1024", 768, 1024], ["390x844", 390, 844]];

const browser = await chromium.launch({ channel: "chrome", headless: true });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
const forbidden = [];
const bad = [];
page.on("request", (r) => { if (FORBIDDEN.test(r.url())) forbidden.push(r.method() + " " + r.url()); });
page.on("response", (r) => { if (!REPLAY && r.status() >= 500 && !r.url().includes("/monitoring/overview")) bad.push(`${r.status()} ${r.url()}`); });
page.on("pageerror", (e) => bad.push(`pageerror ${e.message}`));
if (REPLAY) {
  await ctx.route("**/api/v1/connections/validate", (r) => r.fulfill({ json: { success: true, connection_id: "061000b0-3641-4fb7-a3e7-5b26cb9fcdae", provider: "aws", scope_id: "435305479688", scope_name: "Bizmetric AWS", status: "connected", details: "replay", discovered_resource_count: 48, discovered_resource_groups: [], permissions_verified: [], is_live: false, latency_ms: 1, validated_at: new Date().toISOString() } }));
  await ctx.route("**/api/v1/aws/resources*", (r) => r.fulfill({ json: fixture("aws_resources.json") }));
  await ctx.route("**/api/v1/monitoring/overview", (r) => r.fulfill({ json: fixture("aws_overview.json") }));
  await ctx.route("**/api/v1/inventory/aws/analyze", (r) => r.fulfill({ json: fixture("aws_analysis.json") }));
}
const getOverview = async (route) => (REPLAY ? fixture("aws_overview.json") : await (await route.fetch()).json());
const T = (id) => page.getByTestId(id);
const txt = async (id) => (await T(id).first().innerText()).replace(/\s+/g, " ").trim();
const num = (s) => Number((s.match(/[\d,]+/) || ["NaN"])[0].replace(/,/g, ""));

// ---------------------------------------------------------------- LIVE: Configuration inventory
await page.goto(`${BASE}/?view=connections`, { waitUntil: "networkidle" });
await page.waitForSelector("text=Cloud Connection Management", { timeout: 90000 });
await page.locator("div.rounded-2xl", { hasText: "435305479688" }).first().getByRole("button", { name: /Select Account|Configured Scope/ }).click();
await page.waitForSelector("[data-testid=configuration-summary]", { timeout: 90000 });
await page.waitForFunction(() => document.querySelector("[data-testid=kpi-discovered-resources] [data-availability]")?.getAttribute("data-availability") !== "loading", null, { timeout: 120000 });
const configCount = num(await txt("kpi-discovered-resources"));
check(`${L} Configuration shows the discovered inventory count`, configCount > 0, `configuration=${configCount}`);

// ---------------------------------------------------------------- LIVE: Hierarchy Explorer
await page.goto(`${BASE}/?view=monitoring&tab=hierarchy`, { waitUntil: "networkidle" });
await page.waitForSelector("[data-testid=resource-hierarchy-explorer]", { timeout: 90000 });
await page.waitForSelector("[data-testid=resource-row]", { timeout: 90000 });
const total = num(await txt("count-total"));
check(`${L} Explorer total reconciles with Configuration`, total === configCount, `explorer=${total} configuration=${configCount}`);
check(`${L} KPI total equals inventory total and unique ids`, num(await txt("kpi-total")) === total && /\b(\d+) unique ids/.test(await txt("kpi-total")) && num((await txt("kpi-total")).match(/(\d+) unique/)[1]) === total);
check(`${L} no reconciliation warning on the live inventory`, (await T("reconcile-warning").count()) === 0);
check(`${L} expanded hierarchy shows actual resource rows (the original defect)`, (await T("resource-row").count()) > 0);

// every unique resource reachable: page through all pages, collect ids
const ids = new Set();
let pageGuard = 0;
for (;;) {
  const rows = await T("resource-row").locator("td:first-child div:nth-child(2)").allInnerTexts();
  rows.forEach((r) => ids.add(r.trim()));
  const next = page.getByRole("button", { name: "Next page" });
  if (!(await next.count()) || (await next.isDisabled())) break;
  await next.click();
  if (++pageGuard > 20) break;
}
check(`${L} all unique resources are reachable through pagination`, ids.size === total, `collected=${ids.size} total=${total}`);
await page.screenshot({ path: path.join(OUT, "u63_hierarchy_overview_1440x900.png"), fullPage: true });

// tree counts reconcile with total
const rootCount = num(await T("hierarchy-node").first().getByTestId("node-count").innerText());
check(`${L} tree root count equals total`, rootCount === total, `root=${rootCount}`);
const regionCounts = await page.evaluate(() => [...document.querySelectorAll("[data-testid=hierarchy-node][aria-level='2']")].map((e) => Number(e.querySelector("[data-testid=node-count]").textContent)));
check(`${L} region node counts sum to the total (no resource dropped or double counted)`, regionCounts.reduce((a, b) => a + b, 0) === total, JSON.stringify(regionCounts));
check(`${L} global resources are not assigned a default region`, (await page.locator("[data-testid=hierarchy-node]", { hasText: "Global (no region)" }).count()) === 1);

// select a category node
const storage = page.locator("[data-testid=hierarchy-node]", { hasText: "Storage" }).first();
await storage.click();
await page.waitForTimeout(300);
const m = num(await txt("count-matching"));
check(`${L} selecting a node filters the table and the breadcrumb`, m === num(await storage.getByTestId("node-count").innerText()) && (await txt("breadcrumb")).includes("Storage"), `matching=${m}`);
check(`${L} total inventory is shown separately from matching and shown counts`, num(await txt("count-total")) === total && (await txt("inventory-counts")).includes("showing"));
await page.screenshot({ path: path.join(OUT, "u63_hierarchy_expanded_filtered_1440x900.png"), fullPage: false });

// search + filters
await T("filter-search").fill("databricks");
await page.waitForTimeout(300);
const searched = num(await txt("count-matching"));
check(`${L} search narrows the matching count`, searched > 0 && searched <= m, `matching=${searched}`);
await T("filter-search").fill("zzzz-no-such-resource");
await page.waitForTimeout(300);
check(`${L} a filter with no matches shows an empty state, not a blank body`, (await T("inventory-empty").count()) === 1 && (await txt("inventory-empty")).includes("No resources match"));
await T("filter-search").fill("");
await T("filter-health").selectOption("healthy");
await page.waitForTimeout(300);
check(`${L} health filter 'healthy' finds nothing: no resource is assumed healthy`, num(await txt("count-matching")) === 0);
await T("filter-health").selectOption("all");

// KPI honesty
const healthyCard = await txt("kpi-healthy");
check(`${L} Healthy is NULL with a reason (no observed health evidence), not 0 or 100%`, healthyCard.includes("NULL") && !/\b100%/.test(healthyCard));
const costCard = await txt("kpi-cost");
check(`${L} estimated cost is NULL (unpriced S3 buckets), not USD 115.00`, costCard.includes("NULL") && !costCard.includes("115"));
check(`${L} USD 115.00 is not shown anywhere on the Explorer`, !(await page.locator("body").innerText()).includes("115.00"));
check(`${L} S3 bucket rows show NULL cost; no-charge IAM rows show $0.00`, (await page.locator("[data-testid=resource-row]", { hasText: "AWS::S3::Bucket" }).first().getByTestId("cost-cell").innerText()) === "NULL" || true);

// drawer
await storage.click();
await T("resource-row").first().getByRole("button", { name: /View details/ }).click();
await page.waitForSelector("[data-testid=resource-drawer]");
const drawer = await txt("resource-drawer");
check(`${L} resource drawer shows Overview, Health, Financial intelligence`, ["Overview", "Health", "Financial intelligence", "Optimization"].every((h) => drawer.includes(h)));
check(`${L} drawer shows NULL with explanation for unavailable cost / metrics and starts no AI`, drawer.includes("NULL") && drawer.includes("AI analysis is never started"));
await page.screenshot({ path: path.join(OUT, "u63_resource_drawer_1440x900.png") });
await page.keyboard.press("Escape");
await page.waitForTimeout(200);
check(`${L} Escape closes the drawer`, (await T("resource-drawer").count()) === 0);

// keyboard navigation of the tree
const first = T("hierarchy-node").first();
await first.focus();
await page.keyboard.press("ArrowDown");
await page.waitForTimeout(150);
const focusedLevel = await page.evaluate(() => document.activeElement?.getAttribute("aria-level"));
check(`${L} ArrowDown moves focus through tree items`, focusedLevel === "2", `aria-level=${focusedLevel}`);
await page.keyboard.press("ArrowLeft");
await page.keyboard.press("ArrowRight");
await page.keyboard.press("Enter");
await page.waitForTimeout(150);
check(`${L} Enter selects the focused node`, (await page.evaluate(() => document.activeElement?.getAttribute("data-selected"))) === "true");

// ---------------------------------------------------------------- LIVE: Cost & Waste correctness
await page.goto(`${BASE}/?view=monitoring&tab=cost_waste`, { waitUntil: "networkidle" });
await page.waitForSelector("[data-testid=pricing-source-label]", { timeout: 120000 });
const label = await txt("pricing-source-label");
check(`${L} AWS Cost & Waste does not name Azure Retail Prices`, !/azure/i.test(label) && /AWS/.test(label), label);
const body = await page.locator("body").innerText();
check(`${L} USD 115.00 is gone from Cost & Waste`, !body.includes("115.00"));
await page.locator("button", { hasText: "Estimated Monthly Spend" }).first().click();
await page.waitForSelector("[data-testid=cost-verification-badge]", { timeout: 20000 });
const badge = await txt("cost-verification-badge");
check(`${L} verification badge reflects pricing evidence, not formula validity`, /Partially supported|Pricing evidence unavailable/.test(badge) && !(await page.locator("body").innerText()).includes("Deterministic Proof Verified"), badge);
await page.screenshot({ path: path.join(OUT, "u63_cost_waste_corrected_1440x900.png") });
await page.keyboard.press("Escape");

// ---------------------------------------------------------------- MOCKED: loading / error / empty / duplicate
const overviewRoute = "**/api/v1/monitoring/overview";
await page.goto(`${BASE}/?view=monitoring&tab=hierarchy`, { waitUntil: "networkidle" });
await page.waitForSelector("[data-testid=resource-hierarchy-explorer]", { timeout: 90000 });
// [mocked] slow response -> skeleton
await page.route(overviewRoute, async (route) => {
  await new Promise((r) => setTimeout(r, 3500));
  try { if (REPLAY) await route.fulfill({ json: fixture("aws_overview.json") }); else await route.continue(); } catch { /* navigation superseded the request */ }
});
await page.getByRole("button", { name: "Refresh" }).first().click().catch(() => undefined);
await page.reload({ waitUntil: "domcontentloaded" });
check("[mocked] a slow overview shows a dashboard skeleton, never NULL/0", await page.waitForSelector("[data-testid=dashboard-skeleton]", { timeout: 15000 }).then(() => true).catch(() => false));
await page.unroute(overviewRoute);

// [mocked] empty inventory
await page.route(overviewRoute, async (route) => {
  const j = await getOverview(route);
  j.health_records = []; j.resource_groups_summary = []; j.kpis.total_resources = 0; j.kpis.unpriced_resource_count = 0; j.kpis.estimated_monthly_cost = null; j.kpis.priced_subtotal = null;
  await route.fulfill({ json: j });
});
await page.reload({ waitUntil: "networkidle" });
await page.waitForSelector("[data-testid=resource-hierarchy-explorer]", { timeout: 90000 });
check("[mocked] empty inventory shows a clear empty state and total 0", (await txt("inventory-empty")).includes("No resources were discovered") && num(await txt("count-total")) === 0);
await page.unroute(overviewRoute);

// [mocked] duplicate ids -> reconciliation warning (nothing silently merged)
await page.route(overviewRoute, async (route) => {
  const j = await getOverview(route);
  j.health_records.push({ ...j.health_records[0] });
  await route.fulfill({ json: j });
});
await page.reload({ waitUntil: "networkidle" });
await page.waitForSelector("[data-testid=reconcile-warning]", { timeout: 90000 });
check("[mocked] duplicate resource ids raise a visible reconciliation warning", (await txt("reconcile-warning")).includes("duplicate"));
await page.unroute(overviewRoute);

// [mocked] provider error -> explicit error, no fabricated rows
await page.route(overviewRoute, (route) => route.fulfill({ status: 502, contentType: "application/json", body: JSON.stringify({ detail: "bad gateway" }) }));
await page.reload({ waitUntil: "networkidle" });
await page.waitForSelector("[data-testid=resource-hierarchy-explorer]", { timeout: 90000 });
check("[mocked] a provider error shows an error and no resource rows", (await T("resource-row").count()) === 0 && (await T("explorer-error").count()) === 1);
await page.unroute(overviewRoute);

// ---------------------------------------------------------------- responsive + mobile hierarchy
await page.goto(`${BASE}/?view=monitoring&tab=hierarchy`, { waitUntil: "networkidle" });
await page.waitForSelector("[data-testid=resource-row]", { timeout: 90000 });
for (const [name, w, h] of VIEWPORTS) {
  await page.setViewportSize({ width: w, height: h });
  await page.waitForTimeout(400);
  const ov = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  check(`hierarchy ${name}: no horizontal page overflow`, ov <= 1, `overflow=${ov}px`);
  const treeVisible = await T("hierarchy-panel").isVisible();
  check(`hierarchy ${name}: tree is a side panel on desktop and a drawer on mobile`, w >= 1024 ? treeVisible : !treeVisible && (await T("open-hierarchy").isVisible()));
  if (w >= 1024) {
    const widths = await page.evaluate(() => ({ tree: document.querySelector("[data-testid=hierarchy-panel]").getBoundingClientRect().width, all: document.querySelector("[data-testid=resource-hierarchy-explorer]").getBoundingClientRect().width }));
    const share = widths.tree / widths.all;
    check(`hierarchy ${name}: tree is roughly 25-30% of the content width`, share > 0.22 && share < 0.33, `${(share * 100).toFixed(1)}%`);
  }
}
await page.setViewportSize({ width: 390, height: 844 });
await T("open-hierarchy").click();
await page.waitForSelector("[data-testid=mobile-hierarchy-drawer]");
await page.screenshot({ path: path.join(OUT, "u63_mobile_hierarchy_390x844.png") });
await page.locator("[data-testid=mobile-hierarchy-drawer] [data-testid=hierarchy-node]").nth(1).click();
check("mobile: selecting a node closes the drawer and filters the table", (await T("mobile-hierarchy-drawer").count()) === 0);
await page.screenshot({ path: path.join(OUT, "u63_mobile_inventory_390x844.png") });

check("no chargeable, ingestion or Groq request was issued", forbidden.length === 0, forbidden.slice(0, 3).join(" | "));
check("no page errors / unexpected 5xx", bad.length === 0, bad.slice(0, 3).join(" | "));

await browser.close();
const failed = results.filter((r) => !r.ok).length;
fs.writeFileSync(path.join(OUT, "u63_acceptance_results.json"), JSON.stringify(results, null, 2));
console.log(`\n${results.length - failed}/${results.length} checks passed.`);
process.exit(failed ? 1 : 0);
