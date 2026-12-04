import test from "node:test";
import assert from "node:assert";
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
} from "../src/lib/resourceHierarchy";
import type { ResourceHealthRecord } from "../src/types";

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

// A shape like the real AWS snapshot: global IAM + S3 and regional networking (no default region invented).
const aws: ResourceHealthRecord[] = [
  ...Array.from({ length: 23 }, (_, i) => rec(`arn:iam/role${i}`, { native_type: "AWS::IAM::Role", resource_category: "security", group_id: "global/security" })),
  ...Array.from({ length: 23 }, (_, i) => rec(`arn:s3/b${i}`)),
  rec("arn:vpc/vpc-1", { native_type: "AWS::EC2::VPC", region: "eu-north-1", resource_category: "networking", group_id: "eu-north-1/networking", estimated_monthly_cost: "0.00" }),
  rec("arn:rt/rtb-1", { native_type: "AWS::EC2::RouteTable", region: "eu-north-1", resource_category: "networking", group_id: "eu-north-1/networking", estimated_monthly_cost: "0.00" }),
];

test("AWS tree: Account > Region/Global > Category; every resource reachable exactly once", () => {
  const root = buildHierarchy("aws", "Account 435305479688", aws);
  assert.strictEqual(root.count, 48);
  assert.deepStrictEqual(root.children.map((c) => c.label), ["Global (no region)", "eu-north-1"]);
  const global = root.children[0];
  assert.deepStrictEqual(global.children.map((c) => `${c.label}:${c.count}`), ["Security:23", "Storage:23"]);
  const leafs = root.children.flatMap((r) => r.children);
  const seen = new Set<string>();
  for (const leaf of leafs) for (const r of recordsForNode(leaf, aws)) {
    assert.ok(!seen.has(r.resource_id), "no resource may appear under two nodes");
    seen.add(r.resource_id);
  }
  assert.strictEqual(seen.size, 48);
  assert.strictEqual(recordsForNode(root, aws).length, 48);
  assert.strictEqual(recordsForNode(global, aws).length, 46);
});

test("global resources are never assigned a default region", () => {
  const root = buildHierarchy("aws", "A", aws);
  assert.ok(!root.children.some((c) => c.id === "region:eu-north-1" && c.count === 48));
  assert.strictEqual(root.children[0].match.region, "global");
});

test("Azure / GCP: one level below the scope keyed by the backend group id; no group -> Unassigned", () => {
  const az = [
    rec("a1", { group_id: "rg-prod", region: "eastus", resource_category: "compute" }),
    rec("a2", { group_id: "rg-prod" }),
    rec("a3", { group_id: null }),
    rec("a4", { group_id: undefined }),
  ];
  const root = buildHierarchy("azure", "Subscription", az, [{ group_id: "rg-prod", group_name: "rg-prod", resource_count: 2 } as never]);
  assert.deepStrictEqual(root.children.map((c) => `${c.kind}:${c.count}`), ["group:2", "unassigned:2"]);
  assert.strictEqual(recordsForNode(root.children[1], az).length, 2);
  assert.strictEqual(recordsForNode(root, az).length, 4);
});

test("unknown category is an explicit Unassigned node, not dropped", () => {
  const rows = [rec("x", { resource_category: null as never, group_id: "global/other" }), rec("y")];
  const root = buildHierarchy("aws", "A", rows);
  const cats = root.children[0].children;
  assert.ok(cats.some((c) => c.kind === "unassigned" && c.count === 1));
  assert.strictEqual(root.children[0].count, 2);
});

test("counts reconcile across tree, group summaries, health distribution and KPI total", () => {
  const root = buildHierarchy("aws", "A", aws);
  const groups = [
    { group_id: "global/security", group_name: "", resource_count: 23 },
    { group_id: "global/storage", group_name: "", resource_count: 23 },
    { group_id: "eu-north-1/networking", group_name: "", resource_count: 2 },
  ] as never;
  const rc = reconcile(aws, root, groups, 48);
  assert.strictEqual(rc.ok, true, rc.problems.join("; "));
  assert.strictEqual(rc.total, 48);
  assert.strictEqual(rc.uniqueIds, 48);
});

test("duplicate ids are reported, not silently merged (the 49 vs 48 defect)", () => {
  const dup = [...aws, aws[aws.length - 1]];
  const rc = reconcile(dup, buildHierarchy("aws", "A", dup), null, 49);
  assert.strictEqual(rc.total, 49);
  assert.strictEqual(rc.uniqueIds, 48);
  assert.deepStrictEqual(rc.duplicateIds, ["arn:rt/rtb-1"]);
  assert.strictEqual(rc.ok, false);
  assert.ok(rc.problems[0].includes("duplicate"));
});

test("a mismatched KPI or group total is flagged", () => {
  const rc = reconcile(aws, buildHierarchy("aws", "A", aws), [{ group_id: "x", resource_count: 10 }] as never, 99);
  assert.strictEqual(rc.ok, false);
  assert.ok(rc.problems.some((p) => p.includes("KPI total")) && rc.problems.some((p) => p.includes("Group summaries")));
});

test("empty inventory yields an empty but valid tree", () => {
  const root = buildHierarchy("aws", "A", []);
  assert.strictEqual(root.count, 0);
  assert.strictEqual(root.children.length, 0);
  assert.strictEqual(reconcile([], root, [], 0).ok, true);
});

test("search, type, region, health and tag filters", () => {
  assert.strictEqual(applyFilters(aws, { ...EMPTY_FILTERS, search: "role1" }).length, 11); // role1, role10..role19
  assert.strictEqual(applyFilters(aws, { ...EMPTY_FILTERS, resourceType: "AWS::EC2::VPC" }).length, 1);
  assert.strictEqual(applyFilters(aws, { ...EMPTY_FILTERS, region: "eu-north-1" }).length, 2);
  assert.strictEqual(applyFilters(aws, { ...EMPTY_FILTERS, region: "global" }).length, 46);
  assert.strictEqual(applyFilters(aws, { ...EMPTY_FILTERS, health: "healthy" }).length, 0);
  const tagged = [rec("t1", { tags: { env: "prod" } }), rec("t2", { tags: { env: "dev" } }), rec("t3")];
  assert.strictEqual(applyFilters(tagged, { ...EMPTY_FILTERS, tag: "env" }).length, 2);
  assert.strictEqual(applyFilters(tagged, { ...EMPTY_FILTERS, tag: "env=prod" }).length, 1);
});

test("cost sort keeps unknown (null) costs last in both directions", () => {
  const rows = [rec("a", { estimated_monthly_cost: null }), rec("b", { estimated_monthly_cost: "5.00" }), rec("c", { estimated_monthly_cost: "0.00" })];
  assert.deepStrictEqual(sortRows(rows, "cost", "asc").map((r) => r.resource_id), ["c", "b", "a"]);
  assert.deepStrictEqual(sortRows(rows, "cost", "desc").map((r) => r.resource_id), ["b", "c", "a"]);
});

test("pagination reports total, page range and clamps the page", () => {
  const p = paginate(aws, 1, 25);
  assert.strictEqual(p.total, 48);
  assert.strictEqual(p.rows.length, 25);
  assert.deepStrictEqual(p.range, [1, 25]);
  const last = paginate(aws, 99, 25);
  assert.strictEqual(last.page, 2);
  assert.deepStrictEqual(last.range, [26, 48]);
  assert.strictEqual(paginate([], 1, 25).range, null);
});

test("health distribution never counts unobserved resources as healthy", () => {
  const d = healthDistribution(aws);
  assert.strictEqual(d.healthy, 0);
  assert.strictEqual(d.not_applicable, 48);
});

test("tree search keeps matching branches; node lookup and breadcrumb work", () => {
  const root = buildHierarchy("aws", "A", aws);
  const f = filterTree(root, "network");
  assert.deepStrictEqual(f.children.map((c) => c.id), ["region:eu-north-1"]);
  const node = findNode(root, "region:global/category:storage")!;
  assert.strictEqual(node.count, 23);
  assert.deepStrictEqual(nodePath(root, node.id).map((n) => n.id), ["root", "region:global", "region:global/category:storage"]);
});

test("multiple connections / tenants are isolated by construction: a tree only ever sees its own records", () => {
  const other = [rec("arn:other/1", { region: "us-east-1", group_id: "us-east-1/storage" })];
  const a = buildHierarchy("aws", "A", aws);
  const b = buildHierarchy("aws", "B", other);
  assert.strictEqual(a.count, 48);
  assert.strictEqual(b.count, 1);
  assert.ok(!findNode(a, "region:us-east-1"));
});
