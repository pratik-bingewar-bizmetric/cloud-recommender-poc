// CLI gate for the permanent frontend conventions (CSS at-import prohibition + no internal path
// aliases). Scans frontend-vite/src. Exits non-zero on any violation. Dependencies and build
// artifacts are excluded by the shared scanner.
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { scanConventions } from "./conventions-core.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const srcRoot = join(here, "..", "src");

const { cssAtImport, aliasImport } = scanConventions(srcRoot);
let failed = false;

if (cssAtImport.length) {
  failed = true;
  console.error("CSS at-import statements are prohibited. Violations:");
  for (const v of cssAtImport) console.error("  " + v);
}
if (aliasImport.length) {
  failed = true;
  console.error("Internal path-alias imports are prohibited (use relative imports). Violations:");
  for (const v of aliasImport) console.error("  " + v);
}

if (failed) {
  process.exit(1);
}
console.log("conventions OK: no CSS at-import, no internal path-alias imports in src/.");
