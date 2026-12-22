// Shared scanner for the permanent frontend conventions. Used by check-conventions.mjs (CLI) and
// by the Vitest regression test. Scans FIRST-PARTY source only; dependencies and build artifacts
// are excluded. It detects (1) CSS at-import statements and (2) internal path-alias imports
// (leading "@/" or "~/"). The alias/at-import tokens are built from fragments so this scanner does
// not match itself.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, extname } from "node:path";

const SKIP_DIRS = new Set([
  "node_modules",
  "dist",
  "dist-ssr",
  "coverage",
  "playwright-report",
  "test-results",
  ".vite",
  "assets", // local fonts / binary assets
]);

const AT = "@";
const CSS_AT_IMPORT = new RegExp("^\\s*" + AT + "import\\b", "m");
// import …/from …/import(…)/require(…) whose specifier starts with @/ or ~/
const ALIAS_IMPORT = new RegExp(
  "(?:from\\s+|import\\s*\\(|require\\s*\\()\\s*['\"](?:" + AT + "\\/|~\\/)",
);

const CODE_EXT = new Set([".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"]);

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    const st = statSync(full);
    if (st.isDirectory()) {
      if (!SKIP_DIRS.has(name)) walk(full, out);
    } else {
      out.push(full);
    }
  }
  return out;
}

/** Scan a first-party source root; returns arrays of violating file paths with line numbers. */
export function scanConventions(rootDir) {
  const cssAtImport = [];
  const aliasImport = [];
  for (const file of walk(rootDir)) {
    const ext = extname(file);
    const isCss = ext === ".css";
    const isCode = CODE_EXT.has(ext);
    if (!isCss && !isCode) continue;
    const text = readFileSync(file, "utf8");
    if (isCss && CSS_AT_IMPORT.test(text)) {
      const line = text.split(/\r?\n/).findIndex((l) => CSS_AT_IMPORT.test(l)) + 1;
      cssAtImport.push(`${file}:${line}`);
    }
    if (ALIAS_IMPORT.test(text)) {
      const line = text.split(/\r?\n/).findIndex((l) => ALIAS_IMPORT.test(l)) + 1;
      aliasImport.push(`${file}:${line}`);
    }
  }
  return { cssAtImport, aliasImport };
}
