// Centralized, typed access to NON-SECRET public configuration. The API base defaults to the
// empty string so requests stay SAME-ORIGIN (served through the dev proxy / production reverse
// proxy), which preserves the HttpOnly session cookie and CSRF. No secret is read here.

function intFromEnv(raw: string | undefined, fallback: number): number {
  const n = Number.parseInt(raw ?? "", 10);
  return Number.isFinite(n) && n > 0 ? n : fallback;
}

export const env = {
  /** Empty = same-origin "/api". Only set to an absolute URL for a cross-origin dev setup. */
  apiBaseUrl: (import.meta.env.VITE_CLOUD_RECOMMENDER_API_URL ?? "").replace(/\/+$/, ""),
  refreshIntervalMs: intFromEnv(import.meta.env.VITE_REFRESH_INTERVAL_MS, 5000),
  metadataRefreshIntervalMs: intFromEnv(import.meta.env.VITE_METADATA_REFRESH_INTERVAL_MS, 600000),
  uiKitEnabled: Boolean(import.meta.env.VITE_UI_KIT),
  isDev: import.meta.env.DEV,
  isProd: import.meta.env.PROD,
} as const;
