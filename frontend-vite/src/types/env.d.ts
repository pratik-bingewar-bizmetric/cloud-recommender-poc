/// <reference types="vite/client" />

// Only NON-SECRET public configuration is exposed to the browser via VITE_*.
interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string;
  readonly VITE_REFRESH_INTERVAL_MS?: string;
  readonly VITE_METADATA_REFRESH_INTERVAL_MS?: string;
  readonly VITE_UI_KIT?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
