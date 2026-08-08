import react from '@vitejs/plugin-react';
import path from 'path';
import {defineConfig} from 'vite';

export default defineConfig(() => {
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
      // Proxy API calls to the FastAPI backend during development
      proxy: {
        '/api': {target: 'http://127.0.0.1:8000', changeOrigin: true},
        '/health': {target: 'http://127.0.0.1:8000', changeOrigin: true},
        '/webhooks': {target: 'http://127.0.0.1:8000', changeOrigin: true},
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
  };
});
