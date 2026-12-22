// Fails if the built client bundle contains anything that looks like a secret. Run after `build`.
// Guards the rule that no secret is ever exposed through VITE_* (which inlines values into the
// bundle). Patterns are assembled from fragments so this script does not match itself.
import { readdirSync, readFileSync, statSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join, extname } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const dist = join(here, "..", "dist");

if (!existsSync(dist)) {
  console.error("dist/ not found — run `npm run build` first.");
  process.exit(1);
}

const PATTERNS = [
  { name: "Databricks PAT", re: new RegExp("dapi" + "[0-9a-f]{24,}") },
  { name: "AWS access key id", re: new RegExp("AKIA" + "[0-9A-Z]{16}") },
  { name: "Private key block", re: /-----BEGIN [A-Z ]*PRIVATE KEY-----/ },
  { name: "Slack token", re: new RegExp("xox" + "[baprs]-[0-9A-Za-z-]{10,}") },
  // A secret-bearing key assigned a secret-SHAPED literal (no spaces, >=16 chars). Excludes UI text
  // like password:"Show password"; `password` is intentionally not a key here (too common in UI).
  { name: "Secret assignment", re: /(client_secret|secret_access_key|aws_secret_access_key|private_key|api_key)["']?\s*[:=]\s*["'][A-Za-z0-9+/_-]{16,}["']/i },
];

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full, out);
    else if ([".js", ".mjs", ".css", ".html", ".map"].includes(extname(full))) out.push(full);
  }
  return out;
}

const hits = [];
for (const file of walk(dist)) {
  const text = readFileSync(file, "utf8");
  for (const p of PATTERNS) {
    if (p.re.test(text)) hits.push(`${p.name} in ${file}`);
  }
}

if (hits.length) {
  console.error("Potential secrets found in the built bundle:");
  for (const h of hits) console.error("  " + h);
  process.exit(1);
}
console.log("bundle secret check OK: no secret-shaped strings in dist/.");
