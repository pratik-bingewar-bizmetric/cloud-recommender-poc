import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// NO internal path aliases (permanent convention). jsdom for React Testing Library.
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.{test,spec}.{ts,tsx}"],
    exclude: ["node_modules", "dist", "e2e", "playwright"],
    css: false,
  },
});
