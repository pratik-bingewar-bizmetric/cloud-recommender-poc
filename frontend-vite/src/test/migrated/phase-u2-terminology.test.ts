import { describe, it, expect } from "vitest";
import {
  getCloudTerminology,
  getScopeLabel,
  getGroupLabel,
  getHierarchyLevels,
  formatResourceIdentifier,
} from "../../lib/terminology";
import {
  buildCanonicalResourceUrn,
  toCanonicalDiscoveredResource,
} from "../../types/canonical";
import type { CloudProvider } from "../../types";

describe("Phase U2 Terminology & Canonical URN", () => {
  it("complete terminology coverage across Azure, AWS, and GCP", () => {
    const providers: CloudProvider[] = ["azure", "aws", "gcp"];

    for (const p of providers) {
      const term = getCloudTerminology(p);
      expect(term, `Terminology for ${p} must exist`).toBeTruthy();
      expect(term.provider).toBe(p);
      expect(term.displayName.length).toBeGreaterThan(0);
      expect(term.shortName.length).toBeGreaterThan(0);
      expect(term.officialColor.startsWith("#")).toBe(true);
      expect(term.badgeClass.length).toBeGreaterThan(0);

      const requiredLabels = [
        term.organization,
        term.folderOrManagementGroup,
        term.primaryScope,
        term.resourceGroup,
        term.region,
        term.availabilityZone,
        term.resourceIdentifier,
        term.computeInstance,
        term.serverlessFunction,
        term.containerService,
        term.kubernetesCluster,
        term.blockStorage,
        term.objectStorage,
        term.relationalDatabase,
        term.noSqlDatabase,
        term.virtualNetwork,
        term.subnet,
        term.loadBalancer,
        term.routeTable,
        term.monitoringService,
        term.loggingService,
        term.metricDescriptor,
        term.alertRule,
        term.billingAccount,
        term.costManagementService,
        term.rateCardOrPricingApi,
        term.commitmentDiscount,
        term.iamRoleOrPrincipal,
        term.secretVault,
        term.analyticsWorkspace,
        term.aiTokenService,
      ];

      for (const label of requiredLabels) {
        expect(label, `Label in ${p} must exist`).toBeTruthy();
        expect(label.singular.length, `Label in ${p} must have singular text`).toBeGreaterThan(0);
        expect(label.plural.length, `Label in ${p} must have plural text`).toBeGreaterThan(0);
      }
    }
  });

  it("primary scope and group labels return native terminology", () => {
    expect(getScopeLabel("azure", false)).toBe("Subscription");
    expect(getScopeLabel("azure", true)).toBe("Subscriptions");
    expect(getScopeLabel("aws", false)).toBe("Account");
    expect(getScopeLabel("aws", true)).toBe("Accounts");
    expect(getScopeLabel("gcp", false)).toBe("Project");
    expect(getScopeLabel("gcp", true)).toBe("Projects");

    expect(getGroupLabel("azure", false)).toBe("Resource Group");
    expect(getGroupLabel("azure", true)).toBe("Resource Groups");
    expect(getGroupLabel("aws", false)).toBe("Tag Group / Region");
    expect(getGroupLabel("gcp", false)).toBe("Label Group / Region");
  });

  it("provider hierarchy levels describe native concepts without false equivalences", () => {
    const azureLevels = getHierarchyLevels("azure");
    const awsLevels = getHierarchyLevels("aws");
    const gcpLevels = getHierarchyLevels("gcp");

    expect(azureLevels.length).toBe(4);
    expect(azureLevels[0].key).toBe("tenant");
    expect(azureLevels[1].key).toBe("management_group");
    expect(azureLevels[2].key).toBe("subscription");
    expect(azureLevels[3].key).toBe("resource_group");

    expect(awsLevels.length).toBe(4);
    expect(awsLevels[0].key).toBe("organization");
    expect(awsLevels[1].key).toBe("organizational_unit");
    expect(awsLevels[2].key).toBe("account");
    expect(awsLevels[3].key).toBe("region");

    expect(gcpLevels.length).toBe(3);
    expect(gcpLevels[0].key).toBe("organization");
    expect(gcpLevels[1].key).toBe("folder");
    expect(gcpLevels[2].key).toBe("project");

    expect(azureLevels.some((l) => l.key === "resource_group")).toBe(true);
    expect(awsLevels.some((l) => l.key === "resource_group")).toBe(false);
    expect(gcpLevels.some((l) => l.key === "resource_group")).toBe(false);
  });

  it("formatResourceIdentifier formats native IDs safely", () => {
    expect(formatResourceIdentifier("azure", "")).toBe("null");
    expect(
      formatResourceIdentifier(
        "azure",
        "/subscriptions/sub-123/resourceGroups/rg-prod/providers/Microsoft.Compute/virtualMachines/vm-core"
      )
    ).toBe("vm-core");
    expect(
      formatResourceIdentifier(
        "aws",
        "arn:aws:lambda:eu-north-1:435305479688:function:databricks-s3-ingest"
      )
    ).toBe("databricks-s3-ingest");
    expect(
      formatResourceIdentifier(
        "gcp",
        "//compute.googleapis.com/projects/my-proj/zones/europe-west1-b/instances/gce-worker-1"
      )
    ).toBe("gce-worker-1");
  });

  it("buildCanonicalResourceUrn generates collision-resistant URNs", () => {
    const urn1 = buildCanonicalResourceUrn("aws", "435305479688", "worker-1", "compute", "eu-north-1");
    const urn2 = buildCanonicalResourceUrn("aws", "435305479688", "worker-1", "compute", "us-east-1");
    const urn3 = buildCanonicalResourceUrn("aws", "111222333444", "worker-1", "compute", "eu-north-1");
    const urn4 = buildCanonicalResourceUrn("azure", "sub-123", "worker-1", "compute", "westeurope");
    const urn5 = buildCanonicalResourceUrn("gcp", "proj-999", "worker-1", "compute", "europe-west1");

    const set = new Set([urn1, urn2, urn3, urn4, urn5]);
    expect(set.size, "All 5 URNs must be completely distinct").toBe(5);
    expect(urn1).toBe("urn:finops:res:aws:435305479688:eu-north-1:compute:worker-1");

    const complexArn = "arn:aws:lambda:eu-north-1:435305479688:function:test/processor:v1";
    const complexUrn = buildCanonicalResourceUrn(
      "aws",
      "435305479688",
      complexArn,
      "compute",
      "eu-north-1"
    );
    expect(complexUrn.includes("arn%3Aaws%3Alambda")).toBe(true);
    expect(complexUrn.includes("processor%3Av1")).toBe(true);
  });

  it("toCanonicalDiscoveredResource maps legacy objects correctly", () => {
    const legacy = {
      id: "vol-0a1b2c3d4e5f",
      name: "vol-finops-data",
      category: "storage",
      type: "AWS::EC2::Volume",
      region: "eu-north-1",
      state: "available",
      tags: { Environment: "Production" },
    };

    const canonical = toCanonicalDiscoveredResource(legacy, "aws", "435305479688");

    expect(canonical.provider).toBe("aws");
    expect(canonical.scope_id).toBe("435305479688");
    expect(canonical.native_id).toBe("vol-0a1b2c3d4e5f");
    expect(canonical.name).toBe("vol-finops-data");
    expect(canonical.category).toBe("storage");
    expect(canonical.native_type).toBe("AWS::EC2::Volume");
    expect(canonical.region).toBe("eu-north-1");
    expect(canonical.status_or_state).toBe("available");
    expect(canonical.tags.Environment).toBe("Production");
    expect(canonical.canonical_id).toBe(
      "urn:finops:res:aws:435305479688:eu-north-1:storage:vol-0a1b2c3d4e5f"
    );
  });
});
