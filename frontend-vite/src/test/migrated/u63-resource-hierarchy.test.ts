import { describe, it, expect } from "vitest";
import {
  EMPTY_FILTERS,
  applyFilters,
  buildHierarchy,
  filterTree,
  findNode,
  healthDistribution,
  nodePath,
  paginate,
  reconcile,
  recordsForNode,
  sortRows,
} from "../../lib/resourceHierarchy";
import type { ResourceHealthRecord } from "../../types";

const rec = (id: string, over: Partial<ResourceHealthRecord> = {}): ResourceHealthRecord => ({
  resource_id: id,
  resource_name: id.split("/").pop() ?? id,
  native_type: "AWS::S3::Bucket",
  health_state: "not_applicable",
  summary: "",
  last_checked: "2026-12-04T00:00:00Z",
  telemetry_source: "x",
  region: "global",
  resource_category: "storage",
  group_id: "global/storage",
  tags: {},
  estimated_monthly_cost: null,
  ...over,
});

const aws: ResourceHealthRecord[] = [
  ...Array.from({ length: 23 }, (_, i) =>
    rec(`arn:iam/role${i}`, {
      native_type: "AWS::IAM::Role",
      resource_category: "security",
      group_id: "global/security",
    })
  ),
  ...Array.from({ length: 23 }, (_, i) => rec(`arn:s3/b${i}`)),
  rec("arn:vpc/vpc-1", {
    native_type: "AWS::EC2::VPC",
    region: "eu-north-1",
    resource_category: "networking",
    group_id: "eu-north-1/networking",
    estimated_monthly_cost: "0.00",
  }),
  rec("arn:rt/rtb-1", {
    native_type: "AWS::EC2::RouteTable",
    region: "eu-north-1",
    resource_category: "networking",
    group_id: "eu-north-1/networking",
    estimated_monthly_cost: "0.00",
  }),
];

describe("U6.3 Resource Hierarchy", () => {
  it("AWS tree: Account > Region/Global > Category; every resource reachable exactly once", () => {
    const root = buildHierarchy("aws", "Account 435305479688", aws);
    expect(root.count).toBe(48);
    expect(root.children.map((c) => c.label)).toEqual(["Global (no region)", "eu-north-1"]);
    const global = root.children[0];
    expect(global.children.map((c) => `${c.label}:${c.count}`)).toEqual([
      "Security:23",
      "Storage:23",
    ]);
    const leafs = root.children.flatMap((r) => r.children);
    const seen = new Set<string>();
    for (const leaf of leafs) {
      for (const r of recordsForNode(leaf, aws)) {
        expect(seen.has(r.resource_id), "no resource may appear under two nodes").toBe(false);
        seen.add(r.resource_id);
      }
    }
    expect(seen.size).toBe(48);
    expect(recordsForNode(root, aws).length).toBe(48);
    expect(recordsForNode(global, aws).length).toBe(46);
  });

  it("global resources are never assigned a default region", () => {
    const root = buildHierarchy("aws", "A", aws);
    expect(root.children.some((c) => c.id === "region:eu-north-1" && c.count === 48)).toBe(false);
    expect(root.children[0].match.region).toBe("global");
  });

  it("Azure / GCP: one level below the scope keyed by the backend group id; no group -> Unassigned", () => {
    const az = [
      rec("a1", { group_id: "rg-prod", region: "eastus", resource_category: "compute" }),
      rec("a2", { group_id: "rg-prod" }),
      rec("a3", { group_id: null }),
      rec("a4", { group_id: undefined }),
    ];
    const root = buildHierarchy("azure", "Subscription", az, [
      { group_id: "rg-prod", group_name: "rg-prod", resource_count: 2 } as never,
    ]);
    expect(root.children.map((c) => `${c.kind}:${c.count}`)).toEqual(["group:2", "unassigned:2"]);
    expect(recordsForNode(root.children[1], az).length).toBe(2);
    expect(recordsForNode(root, az).length).toBe(4);
  });

  it("unknown category is an explicit Unassigned node, not dropped", () => {
    const rows = [
      rec("x", { resource_category: null as never, group_id: "global/other" }),
      rec("y"),
    ];
    const root = buildHierarchy("aws", "A", rows);
    const cats = root.children[0].children;
    expect(cats.some((c) => c.kind === "unassigned" && c.count === 1)).toBe(true);
    expect(root.children[0].count).toBe(2);
  });

  it("counts reconcile across tree, group summaries, health distribution and KPI total", () => {
    const root = buildHierarchy("aws", "A", aws);
    const groups = [
      { group_id: "global/security", group_name: "", resource_count: 23 },
      { group_id: "global/storage", group_name: "", resource_count: 23 },
      { group_id: "eu-north-1/networking", group_name: "", resource_count: 2 },
    ] as never;
    const rc = reconcile(aws, root, groups, 48);
    expect(rc.ok, rc.problems.join("; ")).toBe(true);
    expect(rc.total).toBe(48);
    expect(rc.uniqueIds).toBe(48);
  });

  it("duplicate ids are reported, not silently merged (the 49 vs 48 defect)", () => {
    const dup = [...aws, aws[aws.length - 1]];
    const rc = reconcile(dup, buildHierarchy("aws", "A", dup), null, 49);
    expect(rc.total).toBe(49);
    expect(rc.uniqueIds).toBe(48);
    expect(rc.duplicateIds).toEqual(["arn:rt/rtb-1"]);
    expect(rc.ok).toBe(false);
    expect(rc.problems[0].includes("duplicate")).toBe(true);
  });

  it("a mismatched KPI or group total is flagged", () => {
    const rc = reconcile(
      aws,
      buildHierarchy("aws", "A", aws),
      [{ group_id: "x", resource_count: 10 }] as never,
      99
    );
    expect(rc.ok).toBe(false);
    expect(
      rc.problems.some((p) => p.includes("KPI total")) &&
        rc.problems.some((p) => p.includes("Group summaries"))
    ).toBe(true);
  });

  it("empty inventory yields an empty but valid tree", () => {
    const root = buildHierarchy("aws", "A", []);
    expect(root.count).toBe(0);
    expect(root.children.length).toBe(0);
    expect(reconcile([], root, [], 0).ok).toBe(true);
  });

  it("search, type, region, health and tag filters", () => {
    expect(applyFilters(aws, { ...EMPTY_FILTERS, search: "role1" }).length).toBe(11);
    expect(applyFilters(aws, { ...EMPTY_FILTERS, resourceType: "AWS::EC2::VPC" }).length).toBe(1);
    expect(applyFilters(aws, { ...EMPTY_FILTERS, region: "eu-north-1" }).length).toBe(2);
    expect(applyFilters(aws, { ...EMPTY_FILTERS, region: "global" }).length).toBe(46);
    expect(applyFilters(aws, { ...EMPTY_FILTERS, health: "healthy" }).length).toBe(0);
    const tagged = [
      rec("t1", { tags: { env: "prod" } }),
      rec("t2", { tags: { env: "dev" } }),
      rec("t3"),
    ];
    expect(applyFilters(tagged, { ...EMPTY_FILTERS, tag: "env" }).length).toBe(2);
    expect(applyFilters(tagged, { ...EMPTY_FILTERS, tag: "env=prod" }).length).toBe(1);
  });

  it("cost sort keeps unknown (null) costs last in both directions", () => {
    const rows = [
      rec("a", { estimated_monthly_cost: null }),
      rec("b", { estimated_monthly_cost: "5.00" }),
      rec("c", { estimated_monthly_cost: "0.00" }),
    ];
    expect(sortRows(rows, "cost", "asc").map((r) => r.resource_id)).toEqual(["c", "b", "a"]);
    expect(sortRows(rows, "cost", "desc").map((r) => r.resource_id)).toEqual(["b", "c", "a"]);
  });

  it("pagination reports total, page range and clamps the page", () => {
    const p = paginate(aws, 1, 25);
    expect(p.total).toBe(48);
    expect(p.rows.length).toBe(25);
    expect(p.range).toEqual([1, 25]);
    const last = paginate(aws, 99, 25);
    expect(last.page).toBe(2);
    expect(last.range).toEqual([26, 48]);
    expect(paginate([], 1, 25).range).toBeNull();
  });

  it("health distribution never counts unobserved resources as healthy", () => {
    const d = healthDistribution(aws);
    expect(d.healthy).toBe(0);
    expect(d.not_applicable).toBe(48);
  });

  it("tree search keeps matching branches; node lookup and breadcrumb work", () => {
    const root = buildHierarchy("aws", "A", aws);
    const f = filterTree(root, "network");
    expect(f.children.map((c) => c.id)).toEqual(["region:eu-north-1"]);
    const node = findNode(root, "region:global/category:storage")!;
    expect(node.count).toBe(23);
    expect(nodePath(root, node.id).map((n) => n.id)).toEqual([
      "root",
      "region:global",
      "region:global/category:storage",
    ]);
  });

  it("multiple connections / tenants are isolated by construction: a tree only ever sees its own records", () => {
    const other = [rec("arn:other/1", { region: "us-east-1", group_id: "us-east-1/storage" })];
    const a = buildHierarchy("aws", "A", aws);
    const b = buildHierarchy("aws", "B", other);
    expect(a.count).toBe(48);
    expect(b.count).toBe(1);
    expect(findNode(a, "region:us-east-1")).toBeFalsy();
  });
});
