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

// When the live AWS SSO session has expired the account-selection probe cannot succeed. E2E_MOCK_VALIDATE=1
// answers ONLY that probe locally; every figure on the page still comes from the real persisted database.
const mockValidate = (c) => process.env.E2E_MOCK_VALIDATE ? c.route("**/api/v1/connections/validate", (r) => r.fulfill({ json: { success: true, connection_id: "061000b0-3641-4fb7-a3e7-5b26cb9fcdae", provider: "aws", scope_id: "435305479688", scope_name: "Bizmetric AWS", status: "connected", details: "mocked probe", discovered_resource_count: 0, discovered_resource_groups: [], permissions_verified: [], is_live: false, latency_ms: 1, validated_at: new Date().toISOString() } })) : Promise.resolve();
const results = [];
const check = (name, ok, detail = "") => {
  results.push({ name, ok: Boolean(ok), detail });
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  - " + detail : ""}`);
};

const browser = await chromium.launch({ channel: "chrome", headless: true });
const problems = { pageErrors: [], http5xx: [], forbiddenCalls: [] };

async function openTokenEconomics(page, mobile = false) {
  await page.goto(BASE, { waitUntil: "networkidle", timeout: 180000 });
  await page.getByRole("button", { name: /Amazon Web Services/ }).first().click({ timeout: 90000 });
  await page.getByRole("button", { name: /Select Account/ }).first().click({ timeout: 90000 });
  if (mobile) await page.getByLabel("Open mobile navigation menu").click();
  await page.getByRole("button", { name: "Token Economics" }).filter({ visible: true }).last().click({ timeout: 120000 });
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
  await mockValidate(ctx);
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
  check("attribution measured; reconciliation computed from stored raw provider amounts", /Model attribution: \d/.test(attribution) && /Reconciliation: reconciled/i.test(attribution) && /Reconciliation evidence: 100\.0% of rows/.test(attribution), attribution.split("\n").slice(1, 3).join(" / "));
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

  // 2b. Recovered historical coverage: twelve-month trend, daily trend, anomaly
  const monthly = page.locator('[data-testid="aws-token-monthly-trend"]');
  await monthly.scrollIntoViewIfNeeded();
  const monthlyText = await monthly.innerText();
  check("twelve-month trend lists every queried month", (await page.locator('[data-testid="aws-token-month-row"]').count()) >= 12, `${await page.locator('[data-testid="aws-token-month-row"]').count()} months`);
  check("trend shows September spend and queried-no-billing months distinctly", /2026-09[\s\S]*\$67\.9567/.test(monthlyText) && /queried: no AI billing returned/.test(monthlyText));
  check("partial current month is labelled partial, not complete", /2026-12 \(partial 2\/31 days/.test(monthlyText));
  await monthly.screenshot({ path: path.join(OUT, "t13_twelve_month_trend_desktop.png") });
  const dailyEl = page.locator('[data-testid="aws-token-daily-trend"]');
  const dailyText = await dailyEl.innerText();
  check("daily trend shows only actual daily rows (Sep 18 and 19)", (await page.locator('[data-testid="aws-token-day-row"]').count()) === 2 && /2026-09-18/.test(dailyText) && /2026-09-19/.test(dailyText) && /48,751,824|6,867,995/.test(dailyText));
  await dailyEl.screenshot({ path: path.join(OUT, "t13_daily_token_trend_desktop.png") });
  check("anomaly detection reports method and baseline (3 comparable complete months)", /3 comparable complete months/.test(await page.locator('[data-testid="aws-token-anomaly"]').innerText()));
  await page.locator('[data-testid="aws-token-model-portfolio"]').screenshot({ path: path.join(OUT, "t13_model_portfolio_desktop.png") });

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
  const ops = page.locator('[data-testid="aws-token-ops-persisted"]');
  const opsText = await ops.innerText();
  check("persisted CloudWatch evidence shown (us-east-1 Bedrock: 46 datapoints)", /AWS\/Bedrock . us-east-1[\s\S]*available \(46 datapoints\)/.test(opsText) && /90,070/.test(opsText) && /520,694/.test(opsText));
  check("no-datapoint sources are not shown as zero", (await page.locator('[data-testid="aws-token-ops-source"]').filter({ hasText: "no_datapoints" }).count()) === 3);
  check("no live operational acceptance claimed", /no controlled inference has been run/i.test(opsText));
  check("missing live aggregate cards say Unavailable, not zero", (live.match(/Unavailable/g) || []).length >= 5);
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
  await page.waitForSelector('[data-testid="aws-token-groq-panel"] [data-testid="aws-token-rec-card"]', { timeout: 60000 });
  const groqText = await page.locator('[data-testid="aws-token-groq-panel"]').innerText();
  check("persisted Groq recommendations rendered (model, source, 4 cards, hypothesis labels)", /groq_structured_v1/.test(groqText) && /gpt-oss-120b/.test(groqText) && (await page.locator('[data-testid="aws-token-groq-panel"] [data-testid="aws-token-rec-card"]').count()) === 4 && /hypothesis to validate/.test(groqText) && /2\.466718/.test(groqText));
  check("Groq set is not stale and tokens tracked separately", !/STALE/.test(groqText) && /Groq tokens: 4945/.test(groqText));
  await page.waitForSelector('[data-testid="aws-token-deterministic-recs"]');
  await page.locator('[data-testid="aws-token-quantified-scenarios"]').screenshot({ path: path.join(OUT, "t13_scenarios_quantified_desktop.png") });
  await page.locator('[data-testid="aws-token-recommendations"]').screenshot({ path: path.join(OUT, "t13_groq_recommendation_ui_desktop.png") });
  await ctx.close();

  // ---------------- Mobile ----------------
  const mctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true });
  await mockValidate(mctx);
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
