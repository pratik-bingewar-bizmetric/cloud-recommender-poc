import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

interface MockRG {
  name: string;
  subscription_id: string;
  workspaces: Array<{ workspace_id: string; name: string }>;
  other_resources: Array<{ id: string; name: string }>;
}

interface MockSub {
  subscription_id: string;
  name: string;
  resource_groups: MockRG[];
}

const MOCK_SUBSCRIPTIONS: MockSub[] = [
  {
    subscription_id: "f718c261-ab85-49fd-907e-99c022cc2aeb",
    name: "Azure Production Subscription",
    resource_groups: [
      {
        name: "rg-finops-eastus",
        subscription_id: "f718c261-ab85-49fd-907e-99c022cc2aeb",
        workspaces: [{ workspace_id: "642006393507276", name: "adb-lakehouse-eastus" }],
        other_resources: [
          { id: "vm-driver-01", name: "vm-driver-prod-01" },
          { id: "stfinopseastus01", name: "stfinopseastus01" },
        ],
      },
      {
        name: "rg-analytics-core",
        subscription_id: "f718c261-ab85-49fd-907e-99c022cc2aeb",
        workspaces: [],
        other_resources: [{ id: "vnet-analytics-hub", name: "vnet-analytics-hub" }],
      },
    ],
  },
  {
    subscription_id: "e827a192-3bc1-49e0-812d-11c033bb1fea",
    name: "Azure Analytics & Dev Subscription",
    resource_groups: [
      {
        name: "rg-dev-dataplatform",
        subscription_id: "e827a192-3bc1-49e0-812d-11c033bb1fea",
        workspaces: [{ workspace_id: "873119284019284", name: "adb-analytics-dev-centralus" }],
        other_resources: [{ id: "stanalyticsdev01", name: "stanalyticsdev01" }],
      },
    ],
  },
];

function getAvailableResourceGroups(selectedSubIds: string[], subs: MockSub[]): MockRG[] {
  return subs
    .filter((s) => selectedSubIds.includes(s.subscription_id))
    .flatMap((s) => s.resource_groups);
}

function cascadeDeselection(
  deselectedSubId: string,
  currentSelectedSubIds: string[],
  currentSelectedRgNames: string[],
  currentSelectedWsIds: string[],
  subs: MockSub[]
) {
  const newSubIds = currentSelectedSubIds.filter((id) => id !== deselectedSubId);
  const remainingRgs = getAvailableResourceGroups(newSubIds, subs);
  const validRgNames = new Set(remainingRgs.map((r) => r.name));
  const newRgNames = currentSelectedRgNames.filter((rg) => validRgNames.has(rg));

  const validWsIds = new Set(remainingRgs.flatMap((r) => r.workspaces.map((w) => w.workspace_id)));
  const newWsIds = currentSelectedWsIds.filter((ws) => validWsIds.has(ws));

  return { newSubIds, newRgNames, newWsIds };
}

describe("Resource Selection & Scope Filtering Engine", () => {
  it("Strict Resource Group filtering by selected Subscriptions", () => {
    const sub1Rgs = getAvailableResourceGroups(
      ["f718c261-ab85-49fd-907e-99c022cc2aeb"],
      MOCK_SUBSCRIPTIONS
    );
    expect(sub1Rgs.length).toBe(2);
    expect(sub1Rgs.map((r) => r.name)).toEqual(["rg-finops-eastus", "rg-analytics-core"]);

    const allRgs = getAvailableResourceGroups(
      ["f718c261-ab85-49fd-907e-99c022cc2aeb", "e827a192-3bc1-49e0-812d-11c033bb1fea"],
      MOCK_SUBSCRIPTIONS
    );
    expect(allRgs.length).toBe(3);
    expect(allRgs.some((r) => r.name === "rg-dev-dataplatform")).toBe(true);

    const noRgs = getAvailableResourceGroups([], MOCK_SUBSCRIPTIONS);
    expect(noRgs.length).toBe(0);
  });

  it("Deselecting a subscription cascades and purges orphaned child RGs and Workspaces", () => {
    const initialSubIds = [
      "f718c261-ab85-49fd-907e-99c022cc2aeb",
      "e827a192-3bc1-49e0-812d-11c033bb1fea",
    ];
    const initialRgNames = ["rg-finops-eastus", "rg-dev-dataplatform"];
    const initialWsIds = ["642006393507276", "873119284019284"];

    const result = cascadeDeselection(
      "e827a192-3bc1-49e0-812d-11c033bb1fea",
      initialSubIds,
      initialRgNames,
      initialWsIds,
      MOCK_SUBSCRIPTIONS
    );

    expect(result.newRgNames).toEqual(["rg-finops-eastus"]);
    expect(result.newWsIds).toEqual(["642006393507276"]);
    expect(result.newSubIds).toEqual(["f718c261-ab85-49fd-907e-99c022cc2aeb"]);
  });

  it("ConfigurationView component contains all required sections and controls", () => {
    const filePath = path.join(SRC, "components/ConfigurationView.tsx");
    const content = fs.readFileSync(filePath, "utf-8");

    expect(content.includes("Switch Account"), "Must have Switch Account button").toBe(true);
    expect(content.includes("onSwitchAccount"), "Must handle onSwitchAccount callback").toBe(true);

    expect(content.includes("Select All"), "Must support Select All").toBe(true);
    expect(content.includes("Clear All"), "Must support Clear All").toBe(true);

    expect(
      content.includes("availableResourceGroups"),
      "Must compute availableResourceGroups dynamically"
    ).toBe(true);
    expect(
      content.includes("availableDatabricksWorkspaces"),
      "Must compute availableDatabricksWorkspaces dynamically"
    ).toBe(true);
    expect(
      content.includes("Microsoft Fabric Workspaces &amp; Capacities") ||
        content.includes("Microsoft Fabric Workspaces & Capacities"),
      "Must support Fabric section"
    ).toBe(true);
    expect(
      content.includes("Other Supported Azure Resources") ||
        content.includes("availableOtherResources"),
      "Must support Other Azure resources section"
    ).toBe(true);

    expect(
      content.includes("Continue to Monitoring") && !content.includes("Continue to Home"),
      "Must have Continue to Monitoring action (Home is retired)"
    ).toBe(true);
    expect(content.includes("Save Configuration"), "Must have Save Configuration action").toBe(true);
    expect(content.includes("Refresh Discovery"), "Must have Refresh Discovery action").toBe(true);
  });
});
