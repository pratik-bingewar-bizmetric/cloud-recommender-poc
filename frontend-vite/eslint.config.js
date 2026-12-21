import js from "@eslint/js";
import globals from "globals";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";
import tseslint from "typescript-eslint";

// Permanent conventions enforced here:
//  - NO internal path-alias imports (@/… or ~/…): relative imports only.
//  - CSS @import prohibition is enforced by scripts/check-conventions.mjs + a Vitest test
//    (ESLint does not lint .css). See CLAUDE.md.
const noInternalAliases = {
  "no-restricted-imports": [
    "error",
    {
      patterns: [
        { group: ["@/*", "~/*"], message: "Internal path aliases are prohibited; use a relative import (./ or ../)." },
      ],
    },
  ],
};

export default tseslint.config(
  { ignores: ["dist", "node_modules", "coverage", "playwright-report", "src/assets", "public"] },
  {
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    files: ["**/*.{ts,tsx}"],
    languageOptions: { ecmaVersion: 2022, globals: globals.browser },
    plugins: { "react-hooks": reactHooks, "react-refresh": reactRefresh },
    rules: {
      ...reactHooks.configs.recommended.rules,
      "react-refresh/only-export-components": [
        "warn",
        { allowConstantExport: true, allowExportNames: [
          "useActiveCloudContext", "useAuth", "useLogoutPresence",
          "useDataPublicationVersion", "useRefreshManager",
          "canRequestProviderRefresh", "chooseRefreshKind",
          "PROVIDER_REFRESH_ROLES", "VERSION_POLL_MS",
          "getSupportedGranularities",
          "formatObservedAt", "BUCKET_DEFINITIONS", "formatDurationMs",
          "costCell", "toResourceStatus",
        ] },
      ],
      // Empty catch blocks are an accepted best-effort pattern in migrated modules.
      "no-empty": ["error", { allowEmptyCatch: true }],
      ...noInternalAliases,
    },
  },
  {
    // Node-context files (configs, scripts, tests) keep the same alias prohibition.
    files: ["scripts/**/*.{js,mjs}", "*.config.{ts,js}", "src/test/**/*.{ts,tsx}"],
    languageOptions: { globals: { ...globals.node, ...globals.browser } },
    rules: { ...noInternalAliases },
  },
);
