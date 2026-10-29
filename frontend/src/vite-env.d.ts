/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Base URL of the Quantis API; defaults to http://localhost:8000 when unset. */
  readonly VITE_API_BASE_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
