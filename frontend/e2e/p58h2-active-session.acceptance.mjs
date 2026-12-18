/**
 * Phase 05.8-H.2: repeat of the H.1 isolated browser acceptance with the DEPLOYABLE worker
 * entrypoint (python -m cloud_recommender.workers.finops_worker), the viewer/analyst refresh
 * contract (refresh_kind), 5 s publication-version polling latency and no-polling-when-inactive.
 *
 * Real Next.js frontend + real FastAPI + real PostgreSQL (temporary finops_h2_e2e_* database,
 * restricted LOGIN that is only a member of finops_app_runtime, runtime role ENFORCED) + the
 * worker subprocess using the env-gated fake provider handler.
 * Two synthetic tenants, multiple users and tabs. Provider work is counted from the fake
 * provider's call log, not from status codes. No cloud, SQL warehouse or model calls.
 *
 * Prerequisites (see scratch/e2e_h2/README in the evidence MD): setup_db.py create, then
 * services.py start api / start web. This spec starts, kills and restarts the worker itself.
 *
 * Usage: E2E_BASE_URL=http://127.0.0.1:3132 node e2e/p58h2-active-session.acceptance.mjs
 */
import { chromium } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..", "..");
const SCRATCH = path.join(REPO, "scratch", "e2e_h2");
const PY = path.join(REPO, "backend", ".venv", "Scripts", "python.exe");
const BASE = process.env.E2E_BASE_URL || "http://127.0.0.1:3132";
const OUT = path.join(REPO, "docs", "evidence", "05_8h2", "browser");
fs.mkdirSync(OUT, { recursive: true });

const T0 = Date.now();
const results = [];
const notes = [];
const check = (scenario, name, ok, detail = "") => {
  results.push({ scenario, name, ok: Boolean(ok), detail });
  console.log(`${ok ? "PASS" : "FAIL"}  [${scenario}] ${name}${detail ? "  - " + detail : ""}`);
};
const note = (s) => {
  notes.push(s);
  console.log(`NOTE  ${s}`);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const py = (...args) => execFileSync(PY, args, { cwd: SCRATCH, encoding: "utf8" }).trim();
const snap = () => JSON.parse(py("dbq.py", "snapshot"));
const creds = JSON.parse(py("dbq.py", "creds"));
const svc = (...a) => py("services.py", ...a);
const A = "h2-tenant-a";
const B = "h2-tenant-b";
const ms = (iso) => new Date(iso).getTime();
const callsOf = (s, tid, sinceMs = 0) => s.calls.filter((c) => c.tenant_id === tid && ms(c.ts) >= sinceMs);
const liveSessions = (s, tid) => s.sessions.filter((x) => x.tenant_id === tid && x.live).length;
const gaps = (calls) => calls.slice(1).map((c, i) => Math.round((ms(c.ts) - ms(calls[i].ts)) / 1000));
const histCount = (s, tid, trig) =>
  s.history.filter((h) => h.tenant_id === tid && h.trigger_type === trig).reduce((a, h) => a + h.n, 0);
const elapsed = () => `${Math.round((Date.now() - T0) / 1000)}s`;

// ------------------------------------------------------------------ baseline
py("dbq.py", "reset");
for (const f of ["worker_events.jsonl"]) fs.rmSync(path.join(SCRATCH, "run", f), { force: true });
svc("stop", "worker");

const browser = await chromium.launch({ channel: "chrome", headless: true });
const external = [];
const pageLog = new Map(); // page -> {heartbeats:[], polls:[], navs:number}

function instrument(page, label) {
  const log = { label, heartbeats: [], polls: [], triggers: [], navs: 0, refreshReqs: [] };
  pageLog.set(page, log);
  page.on("request", (r) => {
    const u = new URL(r.url());
    if (u.pathname.includes("/api/v1/refresh/") || u.pathname.endsWith("/auth/me")) {
      let body = null;
      try {
        body = JSON.parse(r.postData() || "null");
      } catch {}
      log.refreshReqs.push({ t: Date.now(), path: u.pathname, method: r.method(), body });
    }
    // Anything but the isolated frontend origin (incl. the developer API on :8000) is a violation.
    if (u.origin !== new URL(BASE).origin && !u.protocol.startsWith("data")) {
      external.push(`${label} ${r.method()} ${u.origin}${u.pathname}`);
    }
  });
  page.on("response", (r) => {
    const p = new URL(r.url()).pathname;
    let vis = null;
    try {
      vis = JSON.parse(r.request().postData() || "{}").visibility_state || null;
    } catch {}
    const rec = { t: Date.now(), sent: r.request().timing ? Date.now() : Date.now(), status: r.status(), vis };
    if (p.endsWith("/refresh/presence/heartbeat")) log.heartbeats.push(rec);
    else if (p.endsWith("/refresh/version")) log.polls.push(rec);
    else if (p.endsWith("/refresh/trigger")) {
      let body = null;
      try {
        body = JSON.parse(r.request().postData() || "null");
      } catch {}
      log.triggers.push({ ...rec, kind: body?.refresh_kind ?? null });
    }
  });
  page.on("requestfailed", (r) => {
    const u = new URL(r.url());
    if (u.pathname.startsWith("/api/")) (log.failed = log.failed || []).push({ t: Date.now(), path: u.pathname, err: r.failure()?.errorText });
  });
  page.on("load", () => {
    log.loads = (log.loads || 0) + 1;
  });
  page.on("framenavigated", (f) => {
    if (f === page.mainFrame()) log.navs += 1;
  });
  return log;
}

const probe = async (page) =>
  page.evaluate(() => {
    const el = document.querySelector("[data-testid=refresh-coordinator-probe]");
    if (!el) return null;
    return {
      version: Number(el.getAttribute("data-publication-version")),
      state: el.getAttribute("data-refresh-state"),
      active: Number(el.getAttribute("data-active-sessions")),
      sse: el.getAttribute("data-sse-connected") === "true",
      hbOk: el.getAttribute("data-heartbeat-ok") === "true",
      hbSeconds: Number(el.getAttribute("data-heartbeat-seconds")),
      observedAt: Number(el.getAttribute("data-version-observed-at") || 0),
      polling: el.getAttribute("data-polling-active") === "true",
      polls: Number(el.getAttribute("data-version-polls") || 0),
      refreshKind: el.getAttribute("data-refresh-kind"),
    };
  });

async function uiLogin(ctx, user, label) {
  const page = await ctx.newPage();
  instrument(page, label);
  await page.goto(BASE, { waitUntil: "domcontentloaded" });
  await page.getByTestId("login-username").waitFor({ timeout: 120000 });
  await page.getByTestId("login-username").fill(user);
  await page.getByTestId("login-password").fill(creds[user].password);
  await page.getByTestId("login-submit-btn").click();
  await page.waitForFunction(
    () => document.querySelector("[data-testid=refresh-coordinator-probe]")?.getAttribute("data-heartbeat-ok") === "true",
    null,
    { timeout: 30000 },
  );
  await page.evaluate(() => { window.__h2NoReload = true; });
  return page;
}

async function newTab(ctx, label) {
  const page = await ctx.newPage();
  instrument(page, label);
  await page.goto(BASE, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(
    () => document.querySelector("[data-testid=refresh-coordinator-probe]")?.getAttribute("data-heartbeat-ok") === "true",
    null,
    { timeout: 60000 },
  );
  await page.evaluate(() => { window.__h2NoReload = true; });
  return page;
}
// A full reload would discard this window marker (pushState URL updates do not).
const noReload = (page) => page.evaluate(() => window.__h2NoReload === true);

async function apiCall(page, method, p, body) {
  return page.evaluate(
    async ({ method, p, body }) => {
      const m = document.cookie.match(/(?:^|; )finops_csrf=([^;]*)/);
      const res = await fetch(`/api/v1${p}`, {
        method,
        credentials: "include",
        headers: { "Content-Type": "application/json", ...(m ? { "X-CSRF-Token": decodeURIComponent(m[1]) } : {}) },
        body: body ? JSON.stringify(body) : undefined,
      });
      let json = null;
      try {
        json = await res.json();
      } catch {}
      return { status: res.status, json };
    },
    { method, p, body },
  );
}

async function recordSse(page) {
  await page.evaluate(() => {
    window.__h2sse = [];
    const es = new EventSource("/api/v1/refresh/events");
    es.onmessage = (e) => {
      try {
        window.__h2sse.push({ t: Date.now(), ...JSON.parse(e.data) });
      } catch {}
    };
    window.__h2es = es;
  });
}
const sseEvents = (page) => page.evaluate(() => window.__h2sse || []);

async function hide(page) {
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
    Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
}
async function unhide(page) {
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "visible" });
    Object.defineProperty(document, "hidden", { configurable: true, get: () => false });
    document.dispatchEvent(new Event("visibilitychange"));
  });
}
async function waitFor(fn, timeoutMs, stepMs = 500) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    const v = await fn();
    if (v) return v;
    await sleep(stepMs);
  }
  return null;
}
async function shot(page, name) {
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: false });
}

const st0 = JSON.parse(fs.readFileSync(path.join(SCRATCH, "run", "state.json"), "utf8"));
const connA = st0.connections.find((c) => c.tenant_id === A);
const connB = st0.connections.find((c) => c.tenant_id === B);
const tunedSettings = (conn) => ({
  heartbeat_interval_seconds: 10,
  presence_timeout_seconds: 30,
  hidden_grace_seconds: 10,
  connection_overrides_json: { [conn.connection_id]: { default: conn.interval } },
});

// ================================================================== S1/S3: two tenants, heartbeats
const ctxAlice = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const ctxBob = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const alice1 = await uiLogin(ctxAlice, "alice", "alice-tab1");
const bob = await uiLogin(ctxBob, "bob", "bob-tab1");
const putA = await apiCall(alice1, "PUT", "/refresh/settings", tunedSettings(connA));
const putB = await apiCall(bob, "PUT", "/refresh/settings", tunedSettings(connB));
check("setup", "tenant A and B refresh settings saved through the API", putA.status === 200 && putB.status === 200,
  `A=${putA.status} B=${putB.status}`);
await recordSse(alice1);
await recordSse(bob);
svc("start", "worker");
const tWorker = Date.now();
await alice1.waitForFunction(
  () => document.querySelector("[data-testid=refresh-coordinator-probe]")?.getAttribute("data-heartbeat-seconds") === "10",
  null, { timeout: 20000 },
).catch(() => undefined);
const alicePubs = []; // [t, version] observed in the DOM probe
let lastV = (await probe(alice1)).version;
const watchStart = Date.now();
while (Date.now() - watchStart < 95000) {
  const p = await probe(alice1);
  if (p && p.version !== lastV) {
    alicePubs.push({ t: p.observedAt || Date.now(), v: p.version });
    lastV = p.version;
  }
  await sleep(250);
}
let s = snap();
const a1 = callsOf(s, A, tWorker);
const b1 = callsOf(s, B, tWorker);
check("S1 two tenants", "tenant A provider calls on its 20s schedule", a1.length >= 4 && a1.length <= 6,
  `calls=${a1.length} gaps_s=${JSON.stringify(gaps(a1))}`);
check("S1 two tenants", "tenant B provider calls on its independent 45s schedule", b1.length >= 2 && b1.length <= 3,
  `calls=${b1.length} gaps_s=${JSON.stringify(gaps(b1))}`);
check("S1 two tenants", "every call used the tenant's own connection (no cross-tenant work)",
  s.calls.every((c) => (c.tenant_id === A ? c.connection_id === connA.connection_id : c.connection_id === connB.connection_id)));
const p1 = await probe(alice1);
check("S3 heartbeats", "frontend uses the tenant heartbeat cadence (10s)", p1.hbSeconds === 10, JSON.stringify(p1));
const hb = pageLog.get(alice1).heartbeats.filter((h) => h.t >= watchStart);
const hbGaps = hb.slice(1).map((h, i) => Math.round((h.t - hb[i].t) / 1000));
check("S3 heartbeats", "visible tab heartbeats ~every 10s, all accepted",
  hb.length >= 8 && hb.every((h) => h.status === 200) && hbGaps.every((g) => g >= 8 && g <= 13),
  `n=${hb.length} gaps_s=${JSON.stringify(hbGaps)}`);
check("S3 heartbeats", "server lease is live and renewed (expires ~30s after last visible heartbeat)",
  liveSessions(s, A) === 1 && liveSessions(s, B) === 1, `A=${liveSessions(s, A)} B=${liveSessions(s, B)}`);
// Publication latency: fake provider call time -> DOM version change in alice's tab (no reload).
const a1w = a1.filter((c) => ms(c.ts) >= watchStart);
const lat = a1w.map((c) => {
  const seen = alicePubs.find((p) => p.t >= ms(c.ts));
  return seen ? Math.round((seen.t - ms(c.ts)) / 100) / 10 : null;
}).filter((x) => x !== null);
const latSorted = [...lat].sort((x, y) => x - y);
const pct = (q) => (latSorted.length ? latSorted[Math.min(latSorted.length - 1, Math.floor(q * latSorted.length))] : null);
const latencyStats = { n: lat.length, min: latSorted[0] ?? null, p50: pct(0.5), p95: pct(0.95), max: latSorted.at(-1) ?? null };
check("S9 live UI", "worker publications reach the open tab without reload (5s version poll; <=6s incl. worker commit)",
  lat.length >= a1w.length - 1 && lat.every((x) => x <= 6) && (await noReload(alice1)),
  `latency_s=${JSON.stringify(lat)} stats=${JSON.stringify(latencyStats)} no_reload=${await noReload(alice1)}`);
const pollReqs = pageLog.get(alice1).refreshReqs.filter((r) => r.path.endsWith("/refresh/version") && r.t >= watchStart);
const pollGaps = pollReqs.slice(1).map((r, i) => Math.round((r.t - pollReqs[i].t) / 100) / 10);
check("H2 polling", "single visible tab polls only the lightweight /refresh/version every ~5s",
  pollReqs.length >= 15 && pollReqs.length <= 21 && pollGaps.filter((g) => g < 4 || g > 7).length <= 1,
  `polls_in_95s=${pollReqs.length} gaps_s=${JSON.stringify(pollGaps.slice(0, 8))}...`);
const heavy = pageLog.get(alice1).refreshReqs.filter((r) => r.t >= watchStart && !/\/refresh\/(version|presence\/heartbeat|events)$/.test(r.path));
check("H2 polling", "no other refresh/data endpoint is polled on a timer while idle", heavy.length === 0,
  `other_requests=${heavy.length}`);
const ev1 = await sseEvents(alice1);
const workerSse = ev1.filter((e) => e.event === "data_published" && e.connection_id);
check("S10 SSE", "SSE stream connected for the tenant", ev1.some((e) => e.event === "connected" && e.tenant_id === A));
note(`SSE: ${workerSse.length} worker-originated data_published frames reached the API SSE stream during ${a1.length} worker publications; the in-memory broadcast runs in the worker process, so delivery relied on the 5s /refresh/version poll fallback.`);
check("S10 SSE", "worker->API SSE bridge absent; version-poll fallback delivered every publication (honest)",
  workerSse.length === 0 && lat.length >= a1.length - 1, `worker_frames=${workerSse.length}`);
await shot(alice1, "01_tenantA_alice_active");

// ================================================================== S2: multiple users and tabs + manual refresh
const alice2 = await newTab(ctxAlice, "alice-tab2");
const ctxAdam = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const adam = await uiLogin(ctxAdam, "adam", "adam-tab1");
await waitFor(() => liveSessions(snap(), A) === 3, 15000);
s = snap();
check("S2 users/tabs", "three independent leases for tenant A (2 tabs alice + adam)", liveSessions(s, A) === 3,
  `A=${liveSessions(s, A)}`);
const t2 = Date.now();
await sleep(45000);
s = snap();
const a2 = callsOf(s, A, t2);
const tabPolls = (pg) => pageLog.get(pg).refreshReqs.filter((r) => r.path.endsWith("/refresh/version") && r.t >= t2 + 5000).length;
const pollsTab1 = tabPolls(alice1);
const pollsTab2 = tabPolls(alice2);
check("H2 polling", "two tabs of one browser share version polls (BroadcastChannel): combined <= 1.4x a single tab",
  pollsTab1 + pollsTab2 <= 11 && pollsTab1 + pollsTab2 >= 6,
  `40s window: tab1=${pollsTab1} tab2=${pollsTab2} (two independent tabs would make ~16)`);
check("H2 polling", "both tabs show the same publication version",
  (await probe(alice1)).version === (await probe(alice2)).version, `v=${(await probe(alice1)).version}`);
check("S2 users/tabs", "one fetch per due scope regardless of tab/user count", a2.length >= 2 && a2.length <= 3,
  `calls_in_45s=${a2.length} (3 visible tabs)`);
check("no duplicates", "no duplicate job rows per scope", s.duplicate_job_rows === 0);
const genKeys = s.calls.map((c) => `${c.job_id}:${c.claimed_generation}`);
check("no duplicates", "each claimed job generation executed exactly once", new Set(genKeys).size === genKeys.length,
  `calls=${genKeys.length}`);

// Manual page refresh (auto schedule untouched)
const jobA0 = s.jobs.find((j) => j.tenant_id === A);
const histManual0 = histCount(s, A, "MANUAL_PAGE");
const vBob0 = (await probe(bob)).version;
const vAdam0 = (await probe(adam)).version;
const tClick = Date.now();
await alice1.getByTestId("connections-refresh-btn").click();
await waitFor(() => pageLog.get(alice1).triggers.some((t) => t.t >= tClick), 10000);
const trig = pageLog.get(alice1).triggers.find((t) => t.t >= tClick);
const adamSeen = await waitFor(async () => ((await probe(adam)).version > vAdam0 ? Date.now() : null), 15000, 200);
s = snap();
const jobA1 = s.jobs.find((j) => j.tenant_id === A);
check("S8 manual refresh", "page Refresh button -> /refresh/trigger 200 with refresh_kind=persisted_data (page scope has no connection)",
  trig && trig.status === 200 && trig.kind === "persisted_data", `status=${trig?.status} kind=${trig?.kind}`);
check("S8 manual refresh", "manual refresh recorded for the page scope only (2 sources)",
  histCount(s, A, "MANUAL_PAGE") - histManual0 === 2, `new MANUAL_PAGE rows=${histCount(s, A, "MANUAL_PAGE") - histManual0}`);
check("S8 manual refresh", "manual refresh enqueued no provider job and left the schedule unchanged",
  jobA1.requested_generation - jobA0.requested_generation <= 1 && callsOf(s, A, tClick).length <= 1,
  `requested_generation ${jobA0.requested_generation}->${jobA1.requested_generation}; calls_since_click=${callsOf(s, A, tClick).length} (scheduled)`);
const adamObs = adamSeen || 0;
check("S9 live UI", "other user's tab (adam) sees the manual publication without reload within the 5s poll (+1s)",
  Boolean(adamSeen) && (await noReload(adam)) && trig && adamObs - trig.t <= 6000,
  `trigger_roundtrip_ms=${trig ? trig.t - tClick : "n/a"} visible_after_response_ms=${trig ? adamObs - trig.t : "n/a"}`);
const evA = await sseEvents(alice1);
const evB = await sseEvents(bob);
check("S10 SSE", "API-process manual publication delivered over SSE to tenant A",
  evA.some((e) => e.event === "data_published" && e.trigger_type === "MANUAL_PAGE" && e.t >= tClick));
const bOwnPubs = callsOf(snap(), B, tClick - 1000).length;
check("cross-tenant", "tenant B received no tenant A events; its version moved only by its own worker publications",
  evB.every((e) => e.tenant_id === B) && (await probe(bob)).version - vBob0 <= bOwnPubs,
  `B frames=${evB.length} B version ${vBob0}->${(await probe(bob)).version} B own publications=${bOwnPubs}`);
await shot(adam, "02_tenantA_adam_after_manual_refresh");
for (const pg of [alice1, bob]) await pg.evaluate(() => window.__h2es && window.__h2es.close());

// ================================================================== H2 viewer / analyst refresh contract
const jobsA = (st) => st.jobs.filter((j) => j.tenant_id === A);
const genSum = (st) => jobsA(st).reduce((n, j) => n + j.requested_generation, 0);
const dbVersion = (st) => st.settings.find((x) => x.tenant_id === A).data_publication_version;
const ctxVera = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const vera = await uiLogin(ctxVera, "vera", "vera-tab1");
const veraLog = pageLog.get(vera);
await waitFor(async () => (await probe(vera)).refreshKind === "persisted_data" && veraLog.refreshReqs.some((r) => r.path.endsWith("/auth/me")), 10000);
const pv = await probe(vera);
check("H2 viewer", "viewer (no FinOps role) registers presence and the UI selects refresh_kind=persisted_data",
  veraLog.heartbeats.some((h) => h.status === 200) && pv.refreshKind === "persisted_data", JSON.stringify({ hb: pv.hbOk, kind: pv.refreshKind }));
await sleep(3500); // outside the 3 s manual-refresh coalescing window
let sv0 = snap();
const tVeraClick = Date.now();
await vera.getByTestId("connections-refresh-btn").click();
await waitFor(() => veraLog.triggers.some((t) => t.t >= tVeraClick), 10000);
const veraBtn = veraLog.triggers.find((t) => t.t >= tVeraClick);
check("H2 viewer", "viewer page Refresh button sends refresh_kind=persisted_data and gets 200",
  veraBtn && veraBtn.status === 200 && veraBtn.kind === "persisted_data", `status=${veraBtn?.status} kind=${veraBtn?.kind}`);
await sleep(3500);
sv0 = snap();
const vData = await apiCall(vera, "POST", "/refresh/trigger",
  { page_key: "h2-viewer-probe", data_sources: ["token_telemetry"], trigger_type: "MANUAL_PAGE", refresh_kind: "persisted_data", connection_id: connA.connection_id });
let sv1 = snap();
check("H2 viewer", "viewer data refresh allowed: 200, publication version bumps, no provider job enqueued",
  vData.status === 200 && vData.json?.refresh_kind === "persisted_data" && dbVersion(sv1) > dbVersion(sv0) &&
  jobsA(sv1).length === jobsA(sv0).length && (vData.json?.enqueued_job_ids || []).length === 0,
  `status=${vData.status} version ${dbVersion(sv0)}->${dbVersion(sv1)} gen_sum ${genSum(sv0)}->${genSum(sv1)} kind=${vData.json?.refresh_kind}`);
const vIngest = await apiCall(vera, "POST", "/refresh/trigger",
  { page_key: "h2-viewer-probe", data_sources: ["token_telemetry"], trigger_type: "MANUAL_PAGE", refresh_kind: "provider_ingestion", connection_id: connA.connection_id });
const sv2 = snap();
const vCode = vIngest.json?.error?.message?.error_code || vIngest.json?.detail?.error_code;
check("H2 viewer", "viewer provider ingestion denied: 403 INSUFFICIENT_ROLE_FOR_PROVIDER_REFRESH, no job change",
  vIngest.status === 403 && vCode === "INSUFFICIENT_ROLE_FOR_PROVIDER_REFRESH" && jobsA(sv2).length === jobsA(sv1).length,
  `status=${vIngest.status} code=${vCode}`);
await shot(vera, "02b_tenantA_viewer_persisted_refresh");
await ctxVera.close();

const ctxAna = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const ana = await uiLogin(ctxAna, "ana", "ana-tab1");
await waitFor(async () => (await probe(ana)).refreshKind === "provider_ingestion", 10000);
check("H2 analyst", "FinOpsAnalyst UI selects provider_ingestion capability", (await probe(ana)).refreshKind === "provider_ingestion");
await sleep(3500);
const sa0 = snap();
const tAna = Date.now();
const aIngest = await apiCall(ana, "POST", "/refresh/trigger",
  { page_key: "h2-analyst-probe", data_sources: ["token_telemetry", "dbu_usage"], trigger_type: "MANUAL_PAGE", refresh_kind: "provider_ingestion", connection_id: connA.connection_id });
const sa1 = snap();
check("H2 analyst", "analyst provider ingestion allowed: 200, ai_metrics job enqueued, paid-SQL source reported approval_required (sql_approved=false)",
  aIngest.status === 200 && (aIngest.json?.enqueued_job_ids || []).length === 1 &&
  (aIngest.json?.approval_required_sources || []).includes("dbu_usage") && genSum(sa1) >= genSum(sa0) + 1,
  `status=${aIngest.status} enqueued=${(aIngest.json?.enqueued_job_ids || []).length} approval_required=${JSON.stringify(aIngest.json?.approval_required_sources)} gen_sum ${genSum(sa0)}->${genSum(sa1)} rows ${jobsA(sa0).length}->${jobsA(sa1).length}`);
const tAnaResp = Date.now(); // enqueue is committed when the response arrives
const aiJob = jobsA(sa1).find((j) => j.stream === "ai_metrics");
const gTarget = aiJob ? aiJob.requested_generation : Infinity;
const anaCall = await waitFor(() => {
  const c = snap().calls.filter((x) => x.tenant_id === A && x.job_id && x.claimed_generation >= gTarget);
  return c.length ? c[0] : null;
}, 15000, 300);
await sleep(3000);
const sEnd = snap();
const keys = sEnd.calls.map((c) => `${c.job_id}:${c.claimed_generation}`);
check("H2 analyst", "the analyst's enqueued generation is executed by the worker entrypoint within one tick of commit, once, with no duplicate row",
  Boolean(anaCall) && ms(anaCall.ts) - tAnaResp <= 6000 && new Set(keys).size === keys.length && sEnd.duplicate_job_rows === 0,
  `request_roundtrip_ms=${tAnaResp - tAna} executed_after_commit_s=${anaCall ? Math.round((ms(anaCall.ts) - tAnaResp) / 100) / 10 : "n/a"} generation=${gTarget} job_rows=${jobsA(sEnd).length}`);
await ctxAna.close();

// ================================================================== S12: logout / revocation
const adamCookies = await ctxAdam.cookies();
const tLogout = Date.now();
await adam.getByTestId("app-signout-btn").click();
await adam.getByTestId("login-username").waitFor({ timeout: 15000 });
const tLoggedOut = Date.now();
await sleep(20000);
const postLogout = pageLog.get(adam).refreshReqs.filter((r) => r.t > tLoggedOut + 1000);
const adamProbe = await probe(adam);
check("H2 inactivity", "signed-out tab sends no heartbeats, version polls or SSE for 20s",
  postLogout.length === 0 && adamProbe && !adamProbe.polling && !adamProbe.hbOk,
  `requests=${postLogout.length} ${JSON.stringify(postLogout.slice(0, 3).map((r) => r.path))} polling=${adamProbe?.polling}`);
// Replay of the revoked cookie outside the page
const replayCtx = await browser.newContext();
await replayCtx.addCookies(adamCookies);
const replay = await replayCtx.request.post(`${BASE}/api/v1/refresh/presence/heartbeat`, {
  data: { session_id: "replayed-tab", visibility_state: "visible" },
  headers: { "X-CSRF-Token": adamCookies.find((c) => c.name === "finops_csrf")?.value || "" },
});
check("S12 logout", "revoked session cookie replay is rejected", replay.status() === 401, `status=${replay.status()}`);
await replayCtx.close();
s = snap();
const aAfterLogout = liveSessions(s, A);
const leaseGone = await waitFor(() => (liveSessions(snap(), A) === 2 ? Date.now() : null), 40000);
check("S12 logout", "signed-out user's lease ends (remaining users unaffected)", Boolean(leaseGone),
  `A leases right after sign-out=${aAfterLogout}; lease gone after ${leaseGone ? Math.round((leaseGone - tLogout) / 1000) : "n/a"}s`);
check("S12 logout", "UI sign-out ends that tab's presence lease immediately", aAfterLogout === 2, `A leases right after sign-out=${aAfterLogout}`);
const tPL = Date.now();
const plo = await alice2.evaluate(async () => {
  const m = document.cookie.match(/(?:^|; )finops_csrf=([^;]*)/);
  const sid = window.sessionStorage.getItem("finops_presence_session_id");
  const r = await fetch("/api/v1/refresh/presence/logout", {
    method: "POST", credentials: "include",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": m ? decodeURIComponent(m[1]) : "" },
    body: JSON.stringify({ session_id: sid }),
  });
  return { status: r.status, body: await r.json() };
});
check("S12 logout", "explicit presence logout removes that tab's lease immediately",
  plo.status === 200 && plo.body.active_sessions_count === 1, `status=${plo.status} remaining=${plo.body?.active_sessions_count} in ${Date.now() - tPL}ms`);
const aDuring = callsOf(snap(), A, tLogout).length;
check("S12 logout", "remaining authorized user (alice tab1) keeps tenant A refreshing", aDuring >= 1, `A calls since logout=${aDuring}`);

// ================================================================== S4/S5/S6: closure, queued work, hidden expiry
await alice2.close({ runBeforeUnload: true });
await adam.close({ runBeforeUnload: true });
const tCloseLast = Date.now();
await alice1.close({ runBeforeUnload: true });
const inactiveA = await waitFor(() => (liveSessions(snap(), A) === 0 ? Date.now() : null), 40000, 300);
check("S4 last tab", "closing the last tab ends tenant A presence", Boolean(inactiveA),
  `after ${inactiveA ? inactiveA - tCloseLast : "n/a"}ms (pagehide closing heartbeat)`);
const tHide = Date.now();
await hide(bob);
const bobLog = pageLog.get(bob);
const inactiveB = await waitFor(() => (liveSessions(snap(), B) === 0 ? Date.now() : null), 40000, 300);
check("S6 hidden", "hidden tab lease expires after the hidden grace (10s)", Boolean(inactiveB) && inactiveB - tHide <= 15000,
  `expired after ${inactiveB ? Math.round((inactiveB - tHide) / 100) / 10 : "n/a"}s`);
py("dbq.py", "queue", A);
py("dbq.py", "queue", B);
const tQuiet = Date.now();
await sleep(60000);
s = snap();
const quietA = callsOf(s, A, inactiveA || tCloseLast);
const quietB = callsOf(s, B, (inactiveB || tHide) + 500);
check("S4 last tab", "zero new scheduled provider calls for tenant A after inactivity (60s+)", quietA.length === 0,
  `calls=${quietA.length}`);
check("S6 hidden", "zero new scheduled provider calls for tenant B after hidden expiry", quietB.length === 0, `calls=${quietB.length}`);
const jA = s.jobs.find((j) => j.tenant_id === A);
const jB = s.jobs.find((j) => j.tenant_id === B);
check("S5 queued work", "previously queued jobs are not executed while inactive",
  jA.status === "QUEUED" && jB.status === "QUEUED" && jA.attempts <= 1 && jB.attempts <= 1,
  `A=${jA.status}/attempts ${jA.attempts} B=${jB.status}/attempts ${jB.attempts}`);
const hiddenPolls = bobLog.polls.filter((p) => p.t > tHide + 1000 && p.t < Date.now());
const hiddenBeats = bobLog.heartbeats.filter((p) => p.t > tHide && p.vis === "visible");
check("S6 hidden", "hidden tab sends only its one 'hidden' heartbeat and pauses version polling",
  hiddenPolls.length === 0 && hiddenBeats.length === 0,
  `polls=${hiddenPolls.length} visible_heartbeats=${hiddenBeats.length} hidden_heartbeats=${bobLog.heartbeats.filter((p) => p.t > tHide && p.vis === "hidden").length}`);
await shot(bob, "03_tenantB_hidden_paused");

// ================================================================== S14: worker restart recovery
svc("stop", "worker"); // hard kill (taskkill /F) = crash
py("dbq.py", "stale", A);
const tRestart = Date.now();
svc("start", "worker");
await sleep(15000);
s = snap();
check("S14 worker restart", "no stale presence revival after restart (no calls for inactive tenants)",
  callsOf(s, A, tRestart).length === 0 && callsOf(s, B, tRestart).length === 0,
  `A=${callsOf(s, A, tRestart).length} B=${callsOf(s, B, tRestart).length}`);
const jA2 = s.jobs.find((j) => j.tenant_id === A);
check("S14 worker restart", "crashed worker's expired lease is reclaimed and parked (not executed) while inactive",
  jA2.status === "QUEUED" && jA2.lease_owner === null, `status=${jA2.status} owner=${jA2.lease_owner} attempts=${jA2.attempts}`);
const wh = JSON.parse(fs.readFileSync(path.join(SCRATCH, "run", "worker_health.json"), "utf8"));
check("S14 worker restart", "new worker entrypoint healthy: leader, restricted identity, recovered the expired lease at start",
  wh.status === "running" && wh.healthy && wh.is_scheduler_leader && wh.recovered_leases >= 1 &&
  wh.db_identity?.current_user === "finops_app_runtime" && wh.db_identity?.enforced === true && wh.provider_mode === "fake",
  JSON.stringify({ status: wh.status, healthy: wh.healthy, leader: wh.is_scheduler_leader, recovered: wh.recovered_leases, identity: wh.db_identity?.current_user, paused_inactive: wh.jobs_paused_inactive_total }));

// ================================================================== S7: login incremental catch-up
const loginHist0 = histCount(s, A, "LOGIN");
const ctxA3 = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const ctxA4 = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const tLogin = Date.now();
const [aliceBack, adamBack] = await Promise.all([uiLogin(ctxA3, "alice", "alice-return"), uiLogin(ctxA4, "adam", "adam-return")]);
const firstCatch = await waitFor(() => {
  const c = callsOf(snap(), A, tLogin);
  return c.length ? c[0] : null;
}, 20000, 300);
await sleep(12000);
s = snap();
const catchCalls = callsOf(s, A, tLogin);
const catchWindow = catchCalls.filter((c) => ms(c.ts) - tLogin < 15000);
check("S7 login catch-up", "one incremental catch-up provider call on return (two users logging in together)",
  catchWindow.length === 1, `calls_in_15s=${catchWindow.length}; first after ${firstCatch ? Math.round((ms(firstCatch.ts) - tLogin) / 100) / 10 : "n/a"}s`);
check("S7 login catch-up", "LOGIN catch-up recorded once per source (coalesced across users)",
  histCount(s, A, "LOGIN") - loginHist0 === 3, `new LOGIN rows=${histCount(s, A, "LOGIN") - loginHist0} (3 sources)`);
check("S7 login catch-up", "the parked queued job was the one executed (no new duplicate row)",
  s.duplicate_job_rows === 0 && s.jobs.filter((j) => j.tenant_id === A).length === 1);
check("S7 login catch-up", "tenant B stays paused while A returns", callsOf(s, B, tLogin).length === 0);
await shot(aliceBack, "04_tenantA_return_catchup");
const tUnhide = Date.now();
await unhide(bob);
const bCatch = await waitFor(() => {
  const c = callsOf(snap(), B, tUnhide);
  return c.length ? c[0] : null;
}, 20000, 300);
check("S6 hidden", "returning to the hidden tab restores presence and triggers one catch-up for B",
  Boolean(bCatch) && callsOf(snap(), B, tUnhide).length === 1, `after ${bCatch ? Math.round((ms(bCatch.ts) - tUnhide) / 100) / 10 : "n/a"}s`);

// ================================================================== S10: SSE reconnect after API restart
const vBefore = (await probe(aliceBack)).version;
const tApi = Date.now();
svc("stop", "api");
await waitFor(async () => !(await probe(aliceBack)).sse, 10000, 200);
svc("start", "api");
const reconnected = await waitFor(async () => ((await probe(aliceBack)).sse ? Date.now() : null), 40000, 300);
check("S10 SSE", "SSE reconnects after API restart", Boolean(reconnected), `after ${reconnected ? Math.round((reconnected - tApi) / 1000) : "n/a"}s`);
const tPostApi = Date.now();
const vAfterPub = await waitFor(async () => {
  const c = callsOf(snap(), A, tPostApi);
  if (!c.length) return null;
  const p = await probe(aliceBack);
  const dbv = snap().settings.find((x) => x.tenant_id === A).data_publication_version;
  return p.version === dbv && p.version > vBefore ? { v: p.version, dbv } : null;
}, 45000, 500);
check("S10 SSE", "version reconciled after reconnect; next worker publication visible via fallback",
  Boolean(vAfterPub) && (await noReload(aliceBack)),
  `${JSON.stringify(vAfterPub)} no_reload=${await noReload(aliceBack)} loads=${pageLog.get(aliceBack).loads}`);
await shot(aliceBack, "05_tenantA_after_api_restart");

// ================================================================== final integrity
s = snap();
const allKeys = s.calls.map((c) => `${c.job_id}:${c.claimed_generation}`);
check("no duplicates", "end of run: no duplicate job rows and no double-executed generation",
  s.duplicate_job_rows === 0 && new Set(allKeys).size === allKeys.length, `total calls=${s.calls.length}`);
check("isolation", "browser issued no request outside the isolated origin (no dev API, no internet)", external.length === 0, external.slice(0, 3).join(" | "));

svc("stop", "worker", "--graceful"); // stop file -> drain -> release leases -> exit 0
const whEnd = JSON.parse(fs.readFileSync(path.join(SCRATCH, "run", "worker_health.json"), "utf8"));
const wEvents = fs.readFileSync(path.join(SCRATCH, "run", "worker_events.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l));
check("worker entrypoint", "graceful stop: health=stopped, leadership released, worker_stopped event",
  whEnd.status === "stopped" && !whEnd.is_scheduler_leader && wEvents.at(-1)?.event === "worker_stopped",
  `ticks=${whEnd.ticks} executed=${whEnd.jobs_executed_total} released=${whEnd.released_leases_on_shutdown}`);
const runningLeft = snap().jobs.filter((j) => j.status === "RUNNING").length;
check("worker entrypoint", "no RUNNING lease left behind after graceful stop", runningLeft === 0, `running=${runningLeft}`);
await browser.close();

const summary = {
  phase: "05.8-H.2",
  run_at: new Date(T0).toISOString(),
  duration_s: Math.round((Date.now() - T0) / 1000),
  database: st0.db_name,
  alembic_head: st0.alembic_head,
  passed: results.filter((r) => r.ok).length,
  failed: results.filter((r) => !r.ok).length,
  provider_calls: { [A]: s.calls.filter((c) => c.tenant_id === A).length, [B]: s.calls.filter((c) => c.tenant_id === B).length },
  latency_s: latencyStats,
  results,
  notes,
  provider_call_log: s.calls.map(({ ts, tenant_id, stream, claimed_generation, pid }) => ({ ts, tenant_id, stream, claimed_generation, worker_pid: pid })),
};
fs.writeFileSync(path.join(OUT, "p58h2_results.json"), JSON.stringify(summary, null, 2));
console.log(`\n${summary.passed} passed, ${summary.failed} failed in ${summary.duration_s}s (${elapsed()})`);
process.exit(summary.failed ? 1 : 0);
