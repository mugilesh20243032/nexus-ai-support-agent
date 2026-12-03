/// <reference types="vitest" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server proxies /api to the backend (prod: nginx does the same, and adds the API key server-side).
const target = process.env.API_URL ?? "http://localhost:8101";
const apiKey = process.env.API_KEY;

export default defineConfig({
  plugins: [react()],
  server: {
    port: Number(process.env.VITE_PORT ?? 5173),
    watch: process.env.VITE_POLL === "true" ? { usePolling: true, interval: 300 } : undefined,
    proxy: { "/api": { target, changeOrigin: true, headers: apiKey ? { "x-api-key": apiKey } : undefined } },
  },
  test: { environment: "jsdom", globals: true, setupFiles: ["./src/test/setup.ts"], css: false },
});
