import react from '@vitejs/plugin-react';
import path from 'path';
import {defineConfig} from 'vitest/config';
import {loadEnv} from 'vite';

export default defineConfig(({mode}) => {
  // Single source of truth for the API origin: VITE_API_BASE_URL (.env file).
  // Empty (default) -> the proxy targets the local FastAPI backend on :8000.
  const env = loadEnv(mode, process.cwd(), 'VITE_');
  const apiTarget = (env.VITE_API_BASE_URL || '').replace(/\/+$/, '') || 'http://127.0.0.1:8000';

  return {
    plugins: [react()],
    resolve: {
      alias: {
        '@': path.resolve(__dirname, 'src'),
      },
    },
    server: {
      port: 5173,
      host: '0.0.0.0',
      // Proxy API calls to the FastAPI backend during development. The target
      // follows VITE_API_BASE_URL (the same env var the app uses for direct
      // cross-origin calls); defaults to the local backend on :8000.
      proxy: {
        '/api': {target: apiTarget, changeOrigin: true},
        '/health': {target: apiTarget, changeOrigin: true},
        '/webhooks': {target: apiTarget, changeOrigin: true},
      },
      // HMR is disabled in AI Studio via DISABLE_HMR env var; keep file watching off
      // while an agent is editing to avoid flickering.
      hmr: process.env.DISABLE_HMR !== 'true',
      watch: process.env.DISABLE_HMR === 'true' ? null : {},
    },
    build: {
      outDir: 'dist',
      sourcemap: false,
    },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: './src/test/setup.ts',
      css: false,
    },
  };
});
