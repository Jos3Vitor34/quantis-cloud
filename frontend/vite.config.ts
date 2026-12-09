import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

import { siteMetaPlugin } from "./vite/siteMeta";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const proxyTarget = env.VITE_API_PROXY_TARGET || process.env.VITE_API_PROXY_TARGET;

  return {
    plugins: [
      react(),
      tailwindcss(),
      siteMetaPlugin(env.VITE_SITE_URL),
    ],
    ...(proxyTarget
      ? {
          define: {
            "import.meta.env.VITE_API_BASE_URL": JSON.stringify(""),
          },
        }
      : {}),
    server: {
      port: 5173,
      ...(proxyTarget
        ? {
            proxy: {
              "/api": {
                target: proxyTarget,
                changeOrigin: true,
              },
            },
          }
        : {}),
    },
    test: {
      environment: "jsdom",
      globals: true,
      setupFiles: ["./tests/setup.ts"],
      include: ["tests/**/*.test.{ts,tsx}"],
    },
  };
});
