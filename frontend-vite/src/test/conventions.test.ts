import { describe, it, expect } from "vitest";
import { join } from "node:path";
import { scanConventions } from "../../scripts/conventions-core.mjs";

// Regression guard for the two permanent frontend conventions. If a first-party source file ever
// introduces a prohibited CSS at-import or an internal path-alias import, this test fails.
describe("permanent frontend conventions", () => {
  const result = scanConventions(join(process.cwd(), "src"));

  it("has no prohibited CSS at-import statements in src/", () => {
    expect(result.cssAtImport).toEqual([]);
  });

  it("has no internal path-alias imports in src/ (relative imports only)", () => {
    expect(result.aliasImport).toEqual([]);
  });
});
