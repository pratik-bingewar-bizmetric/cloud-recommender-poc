import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const ROOT = path.resolve(SRC, "..");

describe("Branding & Visual Identity", () => {
  it("Official Bizmetric logo asset exists in public directory", () => {
    const logoPath = path.join(ROOT, "public/bizmetric-logo.png");
    expect(fs.existsSync(logoPath), "bizmetric-logo.png must exist in frontend-vite/public").toBe(
      true
    );
    const stats = fs.statSync(logoPath);
    expect(stats.size, "Bizmetric logo must be a valid non-empty image file").toBeGreaterThan(1000);
  });

  it("LoginPage and Header display official branding and logo without landing policy badge", () => {
    const loginPath = path.join(SRC, "components/LoginPage.tsx");
    const loginContent = fs.readFileSync(loginPath, "utf-8");

    expect(
      loginContent.includes('src="/bizmetric-logo.png"'),
      "LoginPage.tsx must reference /bizmetric-logo.png"
    ).toBe(true);
    expect(
      loginContent.includes('alt="Bizmetric Logo"'),
      "LoginPage.tsx must include accessible alt text for Bizmetric Logo"
    ).toBe(true);
    expect(
      loginContent.includes("Strictly Read-Only"),
      "LoginPage.tsx must not render the policy badge"
    ).toBe(false);

    const headerContent = fs.readFileSync(path.join(SRC, "components/Header.tsx"), "utf-8");
    expect(
      headerContent.includes("FinOps &amp; Infrastructure Intelligence") ||
        headerContent.includes("FinOps & Infrastructure Intelligence"),
      "Header.tsx must display the platform title"
    ).toBe(true);
  });

  it("Zero 'POC' badge text in Sidebar and LoginPage headers", () => {
    const sidebarPath = path.join(SRC, "components/Sidebar.tsx");
    const sidebarContent = fs.readFileSync(sidebarPath, "utf-8");

    expect(
      sidebarContent.includes(">POC</span>"),
      "Sidebar.tsx must not contain a '>POC</span>' badge"
    ).toBe(false);

    const loginPath = path.join(SRC, "components/LoginPage.tsx");
    const loginContent = fs.readFileSync(loginPath, "utf-8");
    expect(
      loginContent.includes(">POC</span>"),
      "LoginPage.tsx must not contain a '>POC</span>' badge"
    ).toBe(false);
  });

  it("Read-Only and Zero-Execution guarantees are prominently stated", () => {
    const connectPath = path.join(SRC, "components/ConnectCloudView.tsx");
    const connectContent = fs.readFileSync(connectPath, "utf-8");

    expect(
      connectContent.includes("Zero-Execution Policy:"),
      "ConnectCloudView must not render the policy banner (U6.1)"
    ).toBe(false);
    const sidebar = fs.readFileSync(path.join(SRC, "components/Sidebar.tsx"), "utf-8");
    expect(sidebar.includes("Zero-Execution"), "Sidebar keeps the zero-execution indicator").toBe(
      true
    );
    expect(
      connectContent.includes("Reader") && connectContent.includes("Cost Management Reader"),
      "ConnectCloudView must specify Reader permissions only"
    ).toBe(true);
  });
});
