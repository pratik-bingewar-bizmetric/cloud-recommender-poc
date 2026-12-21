// Phase 06.3 browser acceptance — verify migrated business views render actual components
// (not placeholders) and routing works. Runs unauthenticated (views redirect to login for
// protected routes; we confirm routing + component presence on the login page and 404).
// Authenticated view verification requires seeded users (06.5 cutover).
//
// Usage: E2E_BASE_URL=http://localhost:5173 node e2e/p63-views-routing.acceptance.mjs
import { chromium } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const BASE = process.env.E2E_BASE_URL || "http://localhost:5173";
const here = dirname(fileURLToPath(import.meta.url));
const shots = join(here, "artifacts", "p63");
mkdirSync(shots, { recursive: true });

let failures = 0;
function check(name, ok, detail = "") {
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  — " + detail : ""}`);
  if (!ok) failures++;
}

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || "chrome" });
try {
  const context = await browser.newContext();
  const page = await context.newPage();

  // Test 1: All protected routes redirect unauthenticated users to /login (no placeholder text).
  const protectedRoutes = [
    "/dashboard", "/architect", "/inventory", "/monitoring", "/compare",
    "/configuration", "/databricks", "/finops", "/connections",
    "/aws", "/access-requests", "/settings",
  ];
  for (const route of protectedRoutes) {
    await page.goto(`${BASE}${route}`, { waitUntil: "networkidle" });
    await page.waitForTimeout(1000);
    const onLogin = page.url().includes("/login");
    check(`${route} redirects to /login when unauthenticated`, onLogin, page.url());
  }

  // Test 2: Login page does NOT show placeholder text (it's the real LoginPage component).
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  await page.getByTestId("login-username").waitFor({ timeout: 15000 });
  const hasPlaceholder = (await page.getByText("being migrated to the React").count()) > 0;
  check("login page is real (no placeholder text)", !hasPlaceholder);

  // Test 3: 404 page is real (not a placeholder).
  await page.goto(`${BASE}/nonexistent-route`, { waitUntil: "networkidle" });
  const has404 = (await page.getByText("Page not found").count()) >= 1;
  check("404 page renders real NotFoundPage", has404);

  // Test 4: OAuth callback routes exist (redirect to login since no session).
  for (const cb of ["/auth/callback", "/auth/microsoft/callback"]) {
    await page.goto(`${BASE}${cb}`, { waitUntil: "networkidle" });
    await page.waitForTimeout(1500);
    check(`${cb} handles OAuth flow (no crash)`, !page.url().includes("error"), page.url());
  }

  // Test 5: Capture screenshots.
  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  await page.getByTestId("login-username").waitFor();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForTimeout(400);
  await page.screenshot({ path: join(shots, "login-desktop.png"), fullPage: false });
  check("desktop login screenshot captured", true);

  await context.close();
} finally {
  await browser.close();
}

console.log(failures === 0 ? "\nALL P63 BROWSER CHECKS PASSED" : `\n${failures} CHECK(S) FAILED`);
process.exit(failures === 0 ? 0 : 1);
