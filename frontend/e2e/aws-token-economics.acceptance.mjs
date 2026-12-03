/**
 * Phase T1.3E: reproducible authenticated browser acceptance for AWS Token Economics.
 *
 * Uses the permitted system Chrome (channel "chrome"); never downloads a browser. Reads persisted
 * Cost Explorer data only: it never clicks a paid or external action, and it asserts that no sync,
 * metric retrieval or Groq generation request is sent. Screenshots go to e2e/artifacts/.
 *
 * Usage: E2E_BASE_URL=http://localhost:3000 node e2e/aws-token-economics.acceptance.mjs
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
const problems = { pageErrors: [], http5xx: [], forbiddenCalls: [] };

async function openTokenEconomics(page, mobile = false) {
  await page.goto(BASE, { waitUntil: "networkidle", timeout: 180000 });
  await page.getByRole("button", { name: /Amazon Web Services/ }).first().click();
  await page.getByRole("button", { name: /Select Account/ }).first().click();
  if (mobile) await page.getByLabel("Open mobile navigation menu").click();
  await page.getByRole("button", { name: "Token Economics" }).filter({ visible: true }).last().click();
  await page.waitForSelector('[data-testid="aws-token-historical"]', { timeout: 120000 });
}

function wire(page) {
  page.on("pageerror", (e) => problems.pageErrors.push(e.message));
  page.on("response", (r) => {
    if (r.status() >= 500) problems.http5xx.push(`${r.status()} ${r.url()}`);
  });
  page.on("request", (r) => {
    const u = r.url();
    if (/\/aws\/ai\/billing\/sync|\/aws\/ai\/metrics\/retrieve|\/aws\/ai\/recommendations\/generate/.test(u)) {
      problems.forbiddenCalls.push(`${r.method()} ${u}`);
    }
  });
}

try {
  // ---------------- Desktop ----------------
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  wire(page);
  await openTokenEconomics(page);
  const root = page.locator('[data-testid="aws-token-economics-root"]');

  // 1. Default historical view is the latest available complete period (not Last 7d)
  await page.waitForSelector('[data-testid="aws-token-coverage"]');
  const coverage = await page.locator('[data-testid="aws-token-coverage"]').innerText();
  check("default view auto-selects latest available billing period", /auto-selected/.test(coverage) && /2026-09-01/.test(coverage), coverage.split("\n")[0]);
  check("default selector is not Last 7d", (await page.getByLabel("AWS Token Date Range").inputValue()) === "auto");
  check("historical spend shows $67.9567", /\$67\.9567/.test(await page.locator('[data-testid="aws-token-spend"]').innerText()));
  check("billed tokens 55,619,819", /55,619,819/.test(await page.locator('[data-testid="aws-token-total"]').innerText()));
  const portfolio = await page.locator('[data-testid="aws-token-model-portfolio"]').innerText();
  const models = ["Claude Opus 5", "OpenAI GPT-6 Astra", "Claude Sonnet 4.5", "Claude Haiku 4.5", "Claude Sonnet 4.6", "Claude Sonnet 4", "Claude Sonnet 5"];
  check("all seven billed models in portfolio", models.every((m) => portfolio.includes(m)));
  check("telemetry time-range/granularity controls hidden for AWS billing view", (await page.getByLabel("Time range selector").count()) === 0);
  check("global architecture-pricing pill not shown for AWS", !(await page.locator("body").innerText()).includes("Pricing: not evaluated"));
  check("exactly one AWS token dashboard", (await page.locator('[data-testid="aws-token-panel"]').count()) === 1);
  const rootText = await root.innerText();
  check("no Azure setup guidance in AWS view", !/Diagnostic Settings|Azure Monitor|Log Analytics/i.test(rootText));
  check("no hardcoded 100% reconciled claim", !/100% reconciled/i.test(rootText));
  const attribution = await page.locator('[data-testid="aws-token-attribution"]').innerText();
  check("attribution measured, reconciliation honestly unavailable", /Model attribution: \d/.test(attribution) && /Reconciliation: unavailable/i.test(attribution), attribution.split("\n").slice(1, 3).join(" / "));
  check("recovery plans shown as not executed", /nothing has been executed/i.test(await page.locator('[data-testid="aws-token-recovery-plans"]').innerText()));
  await page.screenshot({ path: path.join(OUT, "t13_historical_default_desktop.png"), fullPage: true });

  // 2. Date switching: Last 7d has no data and offers the recovery action; no silent substitution
  await page.getByLabel("AWS Token Date Range").selectOption("7d");
  await page.waitForSelector('[data-testid="aws-view-latest-billing"]', { timeout: 60000 });
  const cov7 = await page.locator('[data-testid="aws-token-coverage"]').innerText();
  check("Last 7d reports no records (no September substitution)", /No persisted billing in the selected range/.test(cov7));
  check("spend shows Unavailable for Last 7d", /Unavailable/.test(await page.locator('[data-testid="aws-token-spend"]').innerText()));
  await page.screenshot({ path: path.join(OUT, "t13_historical_range_switch_7d_desktop.png"), fullPage: true });
  await page.locator('[data-testid="aws-view-latest-billing"]').click();
  await page.waitForFunction(() => /67\.9567/.test(document.querySelector('[data-testid="aws-token-spend"]')?.textContent || ""), null, { timeout: 60000 });
  check("View Latest Available Billing Data restores September data", true);

  // 3. Effective pricing
  const eff = page.locator('[data-testid="aws-token-effective-pricing"]');
  await eff.scrollIntoViewIfNeeded();
  const effText = await eff.innerText();
  check("effective pricing shown with separate official coverage", /historical_effective_rate/.test(effText) && /Official catalog coverage: 0\.0% of cost/.test(effText));
  await eff.screenshot({ path: path.join(OUT, "t13_effective_pricing_desktop.png") });

  // 4. Operational source states
  await page.getByRole("button", { name: /Live Operational Telemetry/ }).click();
  await page.waitForSelector('[data-testid="aws-token-live"]');
  const live = await page.locator('[data-testid="aws-token-live"]').innerText();
  check("operational values are Unavailable, not zero", (live.match(/Unavailable/g) || []).length >= 5);
  check("logging state not asserted when not collected", /not collected in this read/i.test(live));
  check("privacy note separates metadata-only from AWS payload logging", /metadata only/i.test(live) && /prompt and response payloads/i.test(live));
  await page.screenshot({ path: path.join(OUT, "t13_operational_states_desktop.png"), fullPage: true });

  // 5. Quantified optimization + Groq UI (generation is NOT triggered)
  await page.getByRole("button", { name: /Optimization Scenarios/ }).click();
  await page.waitForSelector('[data-testid="aws-token-whatif-card"]');
  const scen = await page.locator('[data-testid="aws-token-quantified-scenarios"]').innerText();
  check("15% output reduction quantified as hypothetical ($2.466718)", /2\.466718/.test(scen) && /hypothetical/i.test(scen));
  await page.waitForSelector('[data-testid="aws-token-groq-panel"]');
  const gen = page.locator('[data-testid="aws-generate-ai-recs"]');
  check("Generate AI Recommendations disabled until user authorizes", await gen.isDisabled());
  await page.waitForSelector('[data-testid="aws-token-deterministic-recs"]');
  await page.locator('[data-testid="aws-token-quantified-scenarios"]').screenshot({ path: path.join(OUT, "t13_scenarios_quantified_desktop.png") });
  await page.locator('[data-testid="aws-token-recommendations"]').screenshot({ path: path.join(OUT, "t13_groq_recommendation_ui_desktop.png") });
  await ctx.close();

  // ---------------- Mobile ----------------
  const mctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true });
  const mpage = await mctx.newPage();
  wire(mpage);
  await openTokenEconomics(mpage, true);
  await mpage.waitForSelector('[data-testid="aws-token-coverage"]');
  const overflow = await mpage.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  check("mobile has no horizontal overflow", overflow <= 1, `overflow=${overflow}px`);
  await mpage.screenshot({ path: path.join(OUT, "t13_historical_default_mobile.png"), fullPage: true });
  await mctx.close();

  check("no page errors", problems.pageErrors.length === 0, problems.pageErrors.join("; "));
  check("no HTTP 5xx responses", problems.http5xx.length === 0, problems.http5xx.join("; "));
  check("no chargeable or external call was made (sync, metric retrieval, Groq)", problems.forbiddenCalls.length === 0, problems.forbiddenCalls.join("; "));
} catch (err) {
  check("acceptance run completed without exception", false, String(err).slice(0, 300));
} finally {
  await browser.close();
  fs.writeFileSync(path.join(OUT, "t13_acceptance_results.json"), JSON.stringify({ base: BASE, ranAt: new Date().toISOString(), results }, null, 2));
  const failed = results.filter((r) => !r.ok).length;
  console.log(`\n${results.length - failed}/${results.length} checks passed. Artifacts: ${OUT}`);
  process.exit(failed ? 1 : 0);
}
