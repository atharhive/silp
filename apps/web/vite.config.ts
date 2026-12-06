import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";
import { defineConfig } from "vitest/config";

const api = process.env.SILP_API_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  base: "/app/",
  resolve: { alias: { "@": resolve(process.cwd(), "src") } },
  plugins: [react(), tailwindcss()],
  server: { port: 5173, proxy: { "/api": api, "/healthz": api } },
  preview: { port: 4173, proxy: { "/api": api, "/healthz": api } },
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 700 },
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    css: false,
  },
});
