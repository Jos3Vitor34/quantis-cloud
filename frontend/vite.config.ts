import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

import { siteMetaPlugin } from "./vite/siteMeta";

export default defineConfig(({ mode }) => ({
  plugins: [
    react(),
    tailwindcss(),
    siteMetaPlugin(loadEnv(mode, process.cwd(), "VITE_").VITE_SITE_URL),
  ],
  server: { port: 5173 },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./tests/setup.ts"],
    include: ["tests/**/*.test.{ts,tsx}"],
  },
}));
