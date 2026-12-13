import test from "node:test";
import assert from "node:assert";
import {
  CLOUD_TERMINOLOGY,
  getCloudTerminology,
  getScopeLabel,
  getGroupLabel,
  getHierarchyLevels,
  formatResourceIdentifier,
} from "../src/lib/terminology";
import {
  buildCanonicalResourceUrn,
  toCanonicalDiscoveredResource,
} from "../src/types/canonical";
import { CloudProvider } from "../src/types";

test("Phase U2: complete terminology coverage across Azure, AWS, and GCP", () => {
  const providers: CloudProvider[] = ["azure", "aws", "gcp"];

  for (const p of providers) {
    const term = getCloudTerminology(p);
    assert.ok(term, `Terminology for ${p} must exist`);
    assert.strictEqual(term.provider, p);
    assert.ok(term.displayName.length > 0);
    assert.ok(term.shortName.length > 0);
    assert.ok(term.officialColor.startsWith("#"));
    assert.ok(term.badgeClass.length > 0);

    // Verify all core concept labels exist with singular and plural forms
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
      assert.ok(label, `Label in ${p} must exist`);
      assert.ok(label.singular.length > 0, `Label in ${p} must have singular text`);
      assert.ok(label.plural.length > 0, `Label in ${p} must have plural text`);
    }
  }
});

test("Phase U2: primary scope and group labels return native terminology", () => {
  // Primary Scopes
  assert.strictEqual(getScopeLabel("azure", false), "Subscription");
  assert.strictEqual(getScopeLabel("azure", true), "Subscriptions");
  assert.strictEqual(getScopeLabel("aws", false), "Account");
  assert.strictEqual(getScopeLabel("aws", true), "Accounts");
  assert.strictEqual(getScopeLabel("gcp", false), "Project");
  assert.strictEqual(getScopeLabel("gcp", true), "Projects");

  // Groups / Containers
  assert.strictEqual(getGroupLabel("azure", false), "Resource Group");
  assert.strictEqual(getGroupLabel("azure", true), "Resource Groups");
  assert.strictEqual(getGroupLabel("aws", false), "Tag Group / Region");
  assert.strictEqual(getGroupLabel("gcp", false), "Label Group / Region");
});

test("Phase U2: provider hierarchy levels describe native concepts without false equivalences", () => {
  const azureLevels = getHierarchyLevels("azure");
  const awsLevels = getHierarchyLevels("aws");
  const gcpLevels = getHierarchyLevels("gcp");

  assert.strictEqual(azureLevels.length, 4);
  assert.strictEqual(azureLevels[0].key, "tenant");
  assert.strictEqual(azureLevels[1].key, "management_group");
  assert.strictEqual(azureLevels[2].key, "subscription");
  assert.strictEqual(azureLevels[3].key, "resource_group");

  assert.strictEqual(awsLevels.length, 4);
  assert.strictEqual(awsLevels[0].key, "organization");
  assert.strictEqual(awsLevels[1].key, "organizational_unit");
  assert.strictEqual(awsLevels[2].key, "account");
  assert.strictEqual(awsLevels[3].key, "region");

  assert.strictEqual(gcpLevels.length, 3);
  assert.strictEqual(gcpLevels[0].key, "organization");
  assert.strictEqual(gcpLevels[1].key, "folder");
  assert.strictEqual(gcpLevels[2].key, "project");

  // Ensure Azure RG, AWS Region, and GCP Zone are NOT treated as semantically equivalent
  assert.strictEqual(azureLevels.some((l) => l.key === "resource_group"), true);
  assert.strictEqual(awsLevels.some((l) => l.key === "resource_group"), false);
  assert.strictEqual(gcpLevels.some((l) => l.key === "resource_group"), false);
});

test("Phase U2: formatResourceIdentifier formats native IDs safely", () => {
  assert.strictEqual(formatResourceIdentifier("azure", ""), "null");
  assert.strictEqual(
    formatResourceIdentifier(
      "azure",
      "/subscriptions/sub-123/resourceGroups/rg-prod/providers/Microsoft.Compute/virtualMachines/vm-core"
    ),
    "vm-core"
  );
  assert.strictEqual(
    formatResourceIdentifier(
      "aws",
      "arn:aws:lambda:eu-north-1:435305479688:function:databricks-s3-ingest"
    ),
    "databricks-s3-ingest"
  );
  assert.strictEqual(
    formatResourceIdentifier(
      "gcp",
      "//compute.googleapis.com/projects/my-proj/zones/europe-west1-b/instances/gce-worker-1"
    ),
    "gce-worker-1"
  );
});

test("Phase U2: buildCanonicalResourceUrn generates collision-resistant URNs", () => {
  const urn1 = buildCanonicalResourceUrn("aws", "435305479688", "worker-1", "compute", "eu-north-1");
  const urn2 = buildCanonicalResourceUrn("aws", "435305479688", "worker-1", "compute", "us-east-1");
  const urn3 = buildCanonicalResourceUrn("aws", "111222333444", "worker-1", "compute", "eu-north-1");
  const urn4 = buildCanonicalResourceUrn("azure", "sub-123", "worker-1", "compute", "westeurope");
  const urn5 = buildCanonicalResourceUrn("gcp", "proj-999", "worker-1", "compute", "europe-west1");

  // All 5 have the same resource name ('worker-1'), but different scopes/regions/providers
  const set = new Set([urn1, urn2, urn3, urn4, urn5]);
  assert.strictEqual(set.size, 5, "All 5 URNs must be completely distinct");

  assert.strictEqual(
    urn1,
    "urn:finops:res:aws:435305479688:eu-north-1:compute:worker-1"
  );

  // Test lossless encoding of native ARN with colons and slashes
  const complexArn = "arn:aws:lambda:eu-north-1:435305479688:function:test/processor:v1";
  const complexUrn = buildCanonicalResourceUrn("aws", "435305479688", complexArn, "compute", "eu-north-1");
  assert.ok(complexUrn.includes("arn%3Aaws%3Alambda"));
  assert.ok(complexUrn.includes("processor%3Av1"));
});

test("Phase U2: toCanonicalDiscoveredResource maps legacy objects correctly", () => {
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

  assert.strictEqual(canonical.provider, "aws");
  assert.strictEqual(canonical.scope_id, "435305479688");
  assert.strictEqual(canonical.native_id, "vol-0a1b2c3d4e5f");
  assert.strictEqual(canonical.name, "vol-finops-data");
  assert.strictEqual(canonical.category, "storage");
  assert.strictEqual(canonical.native_type, "AWS::EC2::Volume");
  assert.strictEqual(canonical.region, "eu-north-1");
  assert.strictEqual(canonical.status_or_state, "available");
  assert.strictEqual(canonical.tags.Environment, "Production");
  assert.strictEqual(
    canonical.canonical_id,
    "urn:finops:res:aws:435305479688:eu-north-1:storage:vol-0a1b2c3d4e5f"
  );
});

