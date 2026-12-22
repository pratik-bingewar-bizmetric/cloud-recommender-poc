import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const wizardPath = path.join(SRC, "components/CustomerOnboardingWizard.tsx");
const connectViewPath = path.join(SRC, "components/ConnectCloudView.tsx");
const apiPath = path.join(SRC, "lib/api.ts");

describe("Phase 05.8-D Onboarding Wizard", () => {
  it("CustomerOnboardingWizard implements all 4 providers and 8 onboarding steps", () => {
    const src = fs.readFileSync(wizardPath, "utf8");
    for (const p of ["NATIVE_AZURE", "NATIVE_AWS", "AZURE_DATABRICKS", "AWS_DATABRICKS"]) {
      expect(src.includes(p), `Missing provider ${p}`).toBe(true);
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
      expect(src.includes(s), `Missing onboarding step ${s}`).toBe(true);
    }
    expect(
      src.includes("generateAwsExternalId"),
      "Must support AWS External ID generation"
    ).toBe(true);
    expect(src.includes('type="password"'), "Secret inputs must use password masking").toBe(true);
  });

  it("ConnectCloudView mounts CustomerOnboardingWizard and api.ts exposes lifecycle actions", () => {
    const viewSrc = fs.readFileSync(connectViewPath, "utf8");
    expect(viewSrc.includes("CustomerOnboardingWizard")).toBe(true);
    expect(viewSrc.includes("Guided Onboarding Wizard")).toBe(true);

    const apiSrc = fs.readFileSync(apiPath, "utf8");
    for (const fn of [
      "generateAwsExternalId",
      "rotateConnectionCredentials",
      "disableConnection",
      "enableConnection",
      "archiveConnection",
    ]) {
      expect(apiSrc.includes(fn), `Missing lifecycle client helper ${fn}`).toBe(true);
    }
  });
});
