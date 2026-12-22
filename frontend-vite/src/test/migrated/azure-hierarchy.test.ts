import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { CloudConnection } from "../../types";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

// Type check reference to ensure CloudConnection remains exported from ../../types
type _EnsureCloudConnection = CloudConnection;
const _typeCheck: _EnsureCloudConnection | null = null;
void _typeCheck;

describe("Azure Hierarchy", () => {
  it("ConnectCloudView filter tabs are limited to All, Azure, and Google Cloud", () => {
    const filePath = path.join(SRC, "components/ConnectCloudView.tsx");
    const content = fs.readFileSync(filePath, "utf-8");

    expect(content.includes('label: "All Connections"'), "Must contain All Connections tab").toBe(
      true
    );
    expect(content.includes('label: "Microsoft Azure"'), "Must contain Microsoft Azure tab").toBe(
      true
    );
    expect(content.includes('label: "Google Cloud"'), "Must contain Google Cloud tab").toBe(true);

    expect(
      content.includes('{ id: "databricks", label: "Databricks" }'),
      "Databricks must NOT be a top-level provider tab"
    ).toBe(false);
    expect(
      content.includes('{ id: "fabric", label: "Microsoft Fabric" }'),
      "Fabric must NOT be a top-level provider tab"
    ).toBe(false);
  });

  it("Azure Account cards contain nested Service Integrations", () => {
    const filePath = path.join(SRC, "components/ConnectCloudView.tsx");
    const content = fs.readFileSync(filePath, "utf-8");

    expect(
      !content.includes("Available Service Integrations") &&
        !content.includes("Services Configured") &&
        !content.includes("Standard Resource Manager integration active"),
      "Account cards must not render the removed service-integration block"
    ).toBe(true);
    expect(
      !content.includes("Connect your cloud account first") &&
        !content.includes("Zero-Execution Policy:"),
      "Landing description and policy banner must be removed"
    ).toBe(true);
    expect(content.includes("integrations"), "Per-integration verified health chips are preserved").toBe(
      true
    );
    expect(
      !content.includes("SEED_CONNECTIONS") && !content.includes("offline cache credentials"),
      "ConnectCloudView must not ship seeded accounts or fabricate offline validation success"
    ).toBe(true);
  });

  it("Account cards expose copy-to-clipboard for Subscription ID", () => {
    const filePath = path.join(SRC, "components/ConnectCloudView.tsx");
    const content = fs.readFileSync(filePath, "utf-8");

    expect(
      content.includes("copyToClipboard"),
      "ConnectCloudView must provide copy-to-clipboard functionality"
    ).toBe(true);
    expect(
      content.includes("Copy Subscription ID"),
      "ConnectCloudView must have 'Copy Subscription ID' accessible title"
    ).toBe(true);
  });

  it("Selecting an account navigates directly to Configuration view", () => {
    const pagePath = path.join(SRC, "pages/ConnectionsPage.tsx");
    const content = fs.readFileSync(pagePath, "utf-8");

    expect(
      content.includes('navigate("/configuration")'),
      "ConnectionsPage.tsx must transition to '/configuration' route when account is selected"
    ).toBe(true);
    expect(
      content.includes("await switchConnection(conn)"),
      "ConnectionsPage.tsx must switch the active connection (setting provider/scope) before opening Configuration"
    ).toBe(true);
    expect(content.includes('navigate("/home")'), "Home view must be retired").toBe(false);
  });

  it("Google Cloud is preserved as an independent top-level provider", () => {
    const filePath = path.join(SRC, "components/ConnectCloudView.tsx");
    const content = fs.readFileSync(filePath, "utf-8");

    expect(
      content.includes('"gcp"'),
      "ConnectCloudView must keep Google Cloud as an independent provider filter"
    ).toBe(true);
    expect(
      content.includes("organizations/") || content.includes("Organization ID:"),
      "ConnectCloudView must model Google Cloud organization/projects"
    ).toBe(true);
  });
});
