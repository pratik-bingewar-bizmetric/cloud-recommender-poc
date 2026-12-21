import { defineConfig, devices } from "@playwright/test";

// Foundation E2E config. Business-module acceptance scripts are ported in Phase 06.2+.
// baseURL points at the Vite preview server so both frontends can run on separate ports.
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: "list",
  use: {
    baseURL: process.env.E2E_BASE_URL || "http://127.0.0.1:4173",
    trace: "on-first-retry",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
