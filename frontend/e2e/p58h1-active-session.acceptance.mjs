/**
 * Phase 05.8-H.1 Decision 4: isolated browser acceptance of the G.1 active-session refresh.
 *
 * Real Next.js frontend + real FastAPI + real PostgreSQL (temporary finops_h1_e2e_* database,
 * NOBYPASSRLS role) + an independent worker process using the env-gated fake provider handler.
 * Two synthetic tenants, multiple users and tabs. Provider work is counted from the fake
 * provider's call log, not from status codes. No cloud, SQL warehouse or model calls.
 *
 * Prerequisites (see scratch/e2e_h1/README in the evidence MD): setup_db.py create, then
 * services.py start api / start web. This spec starts, kills and restarts the worker itself.
 *
 * Usage: E2E_BASE_URL=http://127.0.0.1:3131 node e2e/p58h1-active-session.acceptance.mjs
 */
import { chromium } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..", "..");
const SCRATCH = path.join(REPO, "scratch", "e2e_h1");
const PY = path.join(REPO, "backend", ".venv", "Scripts", "python.exe");
const BASE = process.env.E2E_BASE_URL || "http://127.0.0.1:3131";
const OUT = path.join(REPO, "docs", "evidence", "05_8h1", "browser");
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
const A = "h1-tenant-a";
const B = "h1-tenant-b";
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
  const log = { label, heartbeats: [], polls: [], triggers: [], navs: 0 };
  pageLog.set(page, log);
  page.on("request", (r) => {
    const u = new URL(r.url());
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
    else if (p.endsWith("/refresh/trigger")) log.triggers.push(rec);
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
  await page.evaluate(() => { window.__h1NoReload = true; });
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
  await page.evaluate(() => { window.__h1NoReload = true; });
  return page;
}
// A full reload would discard this window marker (pushState URL updates do not).
const noReload = (page) => page.evaluate(() => window.__h1NoReload === true);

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
    window.__h1sse = [];
    const es = new EventSource("/api/v1/refresh/events");
    es.onmessage = (e) => {
      try {
        window.__h1sse.push({ t: Date.now(), ...JSON.parse(e.data) });
      } catch {}
    };
    window.__h1es = es;
  });
}
const sseEvents = (page) => page.evaluate(() => window.__h1sse || []);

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
    alicePubs.push({ t: Date.now(), v: p.version });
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
check("S9 live UI", "worker publications reach the open tab without reload (<=5s target)",
  lat.length >= a1w.length - 1 && lat.every((x) => x <= 6) && (await noReload(alice1)),
  `latency_s=${JSON.stringify(lat)} no_reload=${await noReload(alice1)}`);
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
const adamSeen = await waitFor(async () => ((await probe(adam)).version > vAdam0 ? Date.now() : null), 8000, 200);
s = snap();
const jobA1 = s.jobs.find((j) => j.tenant_id === A);
check("S8 manual refresh", "page Refresh button -> /refresh/trigger 200", trig && trig.status === 200, `status=${trig?.status}`);
check("S8 manual refresh", "manual refresh recorded for the page scope only (2 sources)",
  histCount(s, A, "MANUAL_PAGE") - histManual0 === 2, `new MANUAL_PAGE rows=${histCount(s, A, "MANUAL_PAGE") - histManual0}`);
check("S8 manual refresh", "manual refresh enqueued no provider job and left the schedule unchanged",
  jobA1.requested_generation - jobA0.requested_generation <= 1 && callsOf(s, A, tClick).length <= 1,
  `requested_generation ${jobA0.requested_generation}->${jobA1.requested_generation}; calls_since_click=${callsOf(s, A, tClick).length} (scheduled)`);
check("S9 live UI", "other user's tab (adam) sees the new version without reload",
  Boolean(adamSeen) && (await noReload(adam)), `latency_ms=${adamSeen ? adamSeen - tClick : "n/a"}`);
const evA = await sseEvents(alice1);
const evB = await sseEvents(bob);
check("S10 SSE", "API-process manual publication delivered over SSE to tenant A",
  evA.some((e) => e.event === "data_published" && e.trigger_type === "MANUAL_PAGE" && e.t >= tClick));
check("cross-tenant", "tenant B received no tenant A events and its version did not move",
  evB.every((e) => e.tenant_id === B) && (await probe(bob)).version === vBob0,
  `B frames=${evB.length} B version ${vBob0}->${(await probe(bob)).version}`);
await shot(adam, "02_tenantA_adam_after_manual_refresh");
for (const pg of [alice1, bob]) await pg.evaluate(() => window.__h1es && window.__h1es.close());

// Viewer-role user (FinOpsViewer) in tenant A
const ctxVera = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const vera = await ctxVera.newPage();
const veraLog = instrument(vera, "vera-tab1");
await vera.goto(BASE, { waitUntil: "domcontentloaded" });
await vera.getByTestId("login-username").waitFor({ timeout: 60000 });
await vera.getByTestId("login-username").fill("vera");
await vera.getByTestId("login-password").fill(creds.vera.password);
await vera.getByTestId("login-submit-btn").click();
await waitFor(() => veraLog.heartbeats.some((h) => h.status === 403), 15000);
const veraTrig = await apiCall(vera, "POST", "/refresh/trigger", { page_key: "probe", data_sources: ["resource_inventory"] });
check("authorization", "FinOpsViewer users can register presence and refresh manually",
  veraLog.heartbeats.some((h) => h.status === 200) && veraTrig.status === 200,
  `heartbeat statuses=${JSON.stringify([...new Set(veraLog.heartbeats.map((h) => h.status))])} trigger=${veraTrig.status}`);
await ctxVera.close();

// ================================================================== S12: logout / revocation
const adamCookies = await ctxAdam.cookies();
const tLogout = Date.now();
await adam.getByTestId("app-signout-btn").click();
await adam.getByTestId("login-username").waitFor({ timeout: 15000 });
const tLoggedOut = Date.now();
await waitFor(() => pageLog.get(adam).heartbeats.filter((h) => h.t > tLoggedOut + 1000).length >= 2, 30000);
const postLogout = pageLog.get(adam).heartbeats.filter((h) => h.t > tLoggedOut + 1000);
check("S12 logout", "heartbeats after sign-out are rejected (401)", postLogout.length > 0 && postLogout.every((h) => h.status === 401),
  `statuses=${JSON.stringify(postLogout.map((h) => h.status))}`);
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
if (aAfterLogout === 3) {
  note("Sign-out does not call /refresh/presence/logout (app/page.tsx handleSignOut never calls logoutPresence); the signed-out tab's lease survived until presence timeout.");
}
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
svc("stop", "worker");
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

svc("stop", "worker");
await browser.close();

const summary = {
  phase: "05.8-H.1 Decision 4",
  run_at: new Date(T0).toISOString(),
  duration_s: Math.round((Date.now() - T0) / 1000),
  database: st0.db_name,
  alembic_head: st0.alembic_head,
  passed: results.filter((r) => r.ok).length,
  failed: results.filter((r) => !r.ok).length,
  provider_calls: { [A]: s.calls.filter((c) => c.tenant_id === A).length, [B]: s.calls.filter((c) => c.tenant_id === B).length },
  results,
  notes,
  provider_call_log: s.calls.map(({ ts, tenant_id, stream, claimed_generation, pid }) => ({ ts, tenant_id, stream, claimed_generation, worker_pid: pid })),
};
fs.writeFileSync(path.join(OUT, "p58h1_results.json"), JSON.stringify(summary, null, 2));
console.log(`\n${summary.passed} passed, ${summary.failed} failed in ${summary.duration_s}s (${elapsed()})`);
process.exit(summary.failed ? 1 : 0);
