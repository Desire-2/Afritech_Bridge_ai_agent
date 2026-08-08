/// <reference types="vite/client" />

interface ImportMetaEnv {
  /**
   * Base URL of the AfriTech Bridge AI agent API (FastAPI).
   * Empty (default) = same-origin requests (dev proxy / FastAPI /app).
   */
  readonly VITE_API_BASE_URL?: string;
}
