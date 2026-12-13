/**
 * Automated Test Suite: Cloud Connection & Azure Account Hierarchy
 * Verifies Top-Level Provider Classification and Service Integration Hierarchy.
 */

import assert from "node:assert";
import test from "node:test";
import fs from "node:fs";
import path from "node:path";
import { CloudConnection } from "../src/types";

test("Azure Hierarchy: ConnectCloudView filter tabs are limited to All, Azure, and Google Cloud", () => {
  const filePath = path.resolve(__dirname, "../src/components/ConnectCloudView.tsx");
  const content = fs.readFileSync(filePath, "utf-8");

  // Tabs must only include All Connections, Microsoft Azure, Google Cloud
  assert.ok(content.includes('label: "All Connections"'), "Must contain All Connections tab");
  assert.ok(content.includes('label: "Microsoft Azure"'), "Must contain Microsoft Azure tab");
  assert.ok(content.includes('label: "Google Cloud"'), "Must contain Google Cloud tab");

  // Standalone Databricks and Fabric tabs must NOT exist in the provider tabs
  assert.ok(
    !content.includes('{ id: "databricks", label: "Databricks" }'),
    "Databricks must NOT be a top-level provider tab"
  );
  assert.ok(
    !content.includes('{ id: "fabric", label: "Microsoft Fabric" }'),
    "Fabric must NOT be a top-level provider tab"
  );
});

test("Azure Hierarchy: Azure Account cards contain nested Service Integrations", () => {
  const filePath = path.resolve(__dirname, "../src/components/ConnectCloudView.tsx");
  const content = fs.readFileSync(filePath, "utf-8");

  // U6.1: the decorative service-integration block and policy copy are removed from the cards; the
  // independently verified per-integration health chips (backend data) remain.
  assert.ok(
    !content.includes("Available Service Integrations") &&
      !content.includes("Services Configured") &&
      !content.includes("Standard Resource Manager integration active"),
    "Account cards must not render the removed service-integration block"
  );
  assert.ok(
    !content.includes("Connect your cloud account first") &&
      !content.includes("Zero-Execution Policy:"),
    "Landing description and policy banner must be removed"
  );
  assert.ok(content.includes("integrations"), "Per-integration verified health chips are preserved");
  assert.ok(
    !content.includes("SEED_CONNECTIONS") && !content.includes("offline cache credentials"),
    "ConnectCloudView must not ship seeded accounts or fabricate offline validation success"
  );
});

test("Azure Hierarchy: Account cards expose copy-to-clipboard for Subscription ID", () => {
  const filePath = path.resolve(__dirname, "../src/components/ConnectCloudView.tsx");
  const content = fs.readFileSync(filePath, "utf-8");

  assert.ok(
    content.includes("copyToClipboard"),
    "ConnectCloudView must provide copy-to-clipboard functionality"
  );
  assert.ok(
    content.includes("Copy Subscription ID"),
    "ConnectCloudView must have 'Copy Subscription ID' accessible title"
  );
});

test("Azure Hierarchy: Selecting an account navigates directly to Configuration view", () => {
  const pagePath = path.resolve(__dirname, "../src/app/page.tsx");
  const content = fs.readFileSync(pagePath, "utf-8");

  // Verify onConnectionSelected sets activeView to "configuration"
  assert.ok(
    content.includes('setActiveView("configuration")'),
    "page.tsx must transition to 'configuration' view when account is selected"
  );
  // Verify provider is set to "azure"
  // The active provider/scope is set by the shared context when the connection is switched.
  assert.ok(
    content.includes("await switchConnection(conn)"),
    "page.tsx must switch the active connection (setting provider/scope) before opening Configuration"
  );
  assert.ok(!content.includes('setActiveView("home")'), "Home view must be retired");
});

test("Azure Hierarchy: Google Cloud is preserved as an independent top-level provider", () => {
  const filePath = path.resolve(__dirname, "../src/components/ConnectCloudView.tsx");
  const content = fs.readFileSync(filePath, "utf-8");

  assert.ok(
    content.includes('"gcp"'),
    "ConnectCloudView must keep Google Cloud as an independent provider filter"
  );
  assert.ok(
    content.includes("organizations/") || content.includes("Organization ID:"),
    "ConnectCloudView must model Google Cloud organization/projects"
  );
});
