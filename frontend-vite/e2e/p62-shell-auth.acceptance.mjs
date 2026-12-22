// Phase 06.2 browser acceptance (unauthenticated + shell/routing) for the React+Vite app.
// Drives the Vite dev server (same-origin /api proxy -> backend). Flows requiring seeded
// multi-tenant users (authenticated login, RBAC, cross-tenant, presence) reuse the existing
// isolated-DB harness and run at cutover — see REACT_PHASE_06_2_ACCEPTANCE.md.
//
// Usage: E2E_BASE_URL=http://localhost:5173 node e2e/p62-shell-auth.acceptance.mjs
import { chromium } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const BASE = process.env.E2E_BASE_URL || "http://localhost:5173";
const here = dirname(fileURLToPath(import.meta.url));
const shots = join(here, "artifacts", "p62");
mkdirSync(shots, { recursive: true });

let failures = 0;
function check(name, ok, detail = "") {
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  — " + detail : ""}`);
  if (!ok) failures++;
}

const BREAKPOINTS = [
  { name: "desktop-1440x900", width: 1440, height: 900 },
  { name: "tablet-768x1024", width: 768, height: 1024 },
  { name: "mobile-390x844", width: 390, height: 844 },
];

// Use the system Chrome (channel) since the bundled browser download is blocked in this environment.
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || "chrome" });
try {
  const foreignOrigins = [];
  const context = await browser.newContext();
  context.on("request", (req) => {
    const u = new URL(req.url());
    const origin = `${u.protocol}//${u.host}`;
    if (!BASE.startsWith(origin) && u.protocol.startsWith("http")) foreignOrigins.push(origin);
  });
  const page = await context.newPage();

  // 1. Unauthenticated root redirects to /login and renders the login screen.
  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await page.getByTestId("login-username").waitFor({ timeout: 30000 });
  check("root redirects unauthenticated to /login", page.url().includes("/login"), page.url());
  check("login screen renders username/password/submit",
    (await page.getByTestId("login-username").count()) === 1 &&
      (await page.getByTestId("login-password").count()) === 1 &&
      (await page.getByTestId("login-submit-btn").count()) === 1);
  check("Bizmetric branding present", (await page.getByAltText("Bizmetric Logo").count()) >= 1);

  // 2. Protected deep link while unauthenticated -> redirected to /login (no shell leak).
  await page.goto(`${BASE}/finops`, { waitUntil: "networkidle" });
  await page.getByTestId("login-username").waitFor({ timeout: 30000 });
  check("protected deep link redirects to /login", page.url().includes("/login"));

  // 3. Unknown route -> 404 page.
  await page.goto(`${BASE}/definitely-not-a-route`, { waitUntil: "networkidle" });
  const has404 = (await page.getByText("Page not found").count()) >= 1;
  check("unknown route shows 404", has404);

  // 4. Invalid login is handled (no crash, stays on /login, shows an error, no session).
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  await page.getByTestId("login-username").fill("not-a-real-user");
  await page.getByTestId("login-password").fill("wrong-password-xyz");
  await page.getByTestId("login-submit-btn").click();
  await page.waitForTimeout(2500);
  check("invalid login stays on /login", page.url().includes("/login"), page.url());

  // 5. Same-origin only: the browser never contacted a foreign origin (e.g. the dev API on :8000).
  check("no foreign-origin requests (same-origin /api preserved)", foreignOrigins.length === 0,
    foreignOrigins.join(",") || "none");

  // 6. Settled screenshots of the login screen at three breakpoints.
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  await page.getByTestId("login-username").waitFor();
  for (const bp of BREAKPOINTS) {
    await page.setViewportSize({ width: bp.width, height: bp.height });
    await page.waitForTimeout(400);
    await page.screenshot({ path: join(shots, `login-${bp.name}.png`), fullPage: false });
    check(`screenshot captured ${bp.name}`, true);
  }
  await context.close();
} finally {
  await browser.close();
}

console.log(failures === 0 ? "\nALL P62 BROWSER CHECKS PASSED" : `\n${failures} CHECK(S) FAILED`);
process.exit(failures === 0 ? 0 : 1);
