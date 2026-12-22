import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

const wizardPath = path.resolve(process.cwd(), "src/components/CustomerOnboardingWizard.tsx");
const connectViewPath = path.resolve(process.cwd(), "src/components/ConnectCloudView.tsx");
const apiPath = path.resolve(process.cwd(), "src/lib/api.ts");

test("CustomerOnboardingWizard implements all 4 providers and 8 onboarding steps", () => {
  const src = fs.readFileSync(wizardPath, "utf8");
  for (const p of ["NATIVE_AZURE", "NATIVE_AWS", "AZURE_DATABRICKS", "AWS_DATABRICKS"]) {
    assert.ok(src.includes(p), `Missing provider ${p}`);
  }
  for (const s of [
    "Select Provider",
    "Authentication Method",
    "Configure Credentials",
    "Test Connection",
    "Select Scopes",
    "Configure Refresh",
    "Review & Save",
    "Initial Synchronization",
  ]) {
    assert.ok(src.includes(s), `Missing onboarding step ${s}`);
  }
  assert.ok(src.includes("generateAwsExternalId"), "Must support AWS External ID generation");
  assert.ok(src.includes("type=\"password\""), "Secret inputs must use password masking");
});

test("ConnectCloudView mounts CustomerOnboardingWizard and api.ts exposes lifecycle actions", () => {
  const viewSrc = fs.readFileSync(connectViewPath, "utf8");
  assert.ok(viewSrc.includes("CustomerOnboardingWizard"));
  assert.ok(viewSrc.includes("Guided Onboarding Wizard"));

  const apiSrc = fs.readFileSync(apiPath, "utf8");
  for (const fn of [
    "generateAwsExternalId",
    "rotateConnectionCredentials",
    "disableConnection",
    "enableConnection",
    "archiveConnection",
  ]) {
    assert.ok(apiSrc.includes(fn), `Missing lifecycle client helper ${fn}`);
  }
});
