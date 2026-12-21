import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// NO internal path aliases are configured here (permanent convention: relative imports only).
// The dev server proxies /api and /health to the backend so the browser stays SAME-ORIGIN and the
// HttpOnly session cookie + CSRF are preserved exactly as under Next.js. The backend URL is read
// from a server-side env (INTERNAL_BACKEND_URL / BACKEND_URL), never from a VITE_* variable, so it
// is not embedded in the client bundle.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), ""); // include non-VITE_ vars for the dev proxy target only
  const backend = env.INTERNAL_BACKEND_URL || env.BACKEND_URL || "http://127.0.0.1:8000";
  return {
    plugins: [react()],
    server: {
      port: 5173,
      strictPort: false,
      proxy: {
        "/api": { target: backend, changeOrigin: false },
        "/health": { target: backend, changeOrigin: false },
      },
    },
    preview: { port: 4173 },
    build: { outDir: "dist", sourcemap: false },
  };
});
