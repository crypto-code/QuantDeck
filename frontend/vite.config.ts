import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "node:path";

const apiPort = process.env.ALPHASCOPE_API_PORT ?? "8011";
const devPort = Number(process.env.VITE_PORT ?? 5173);

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": path.resolve(__dirname, "./src") },
  },
  server: {
    port: devPort,
    proxy: {
      "/api": { target: `http://127.0.0.1:${apiPort}`, changeOrigin: true },
      "/ws": { target: `ws://127.0.0.1:${apiPort}`, ws: true },
    },
  },
  build: {
    // Raise the inline threshold so small modules aren't split into tiny chunks
    assetsInlineLimit: 4096,
    rollupOptions: {
      output: {
        // Keep lazy page chunks separate so the initial JS payload stays small
        manualChunks(id) {
          if (!id.includes("node_modules")) return;
          if (["lightweight-charts", "recharts", "d3-", "victory-vendor"].some((pkg) => id.includes(pkg))) {
            return "charts";
          }
          if (id.includes("framer-motion")) return "motion";
          if (id.includes("@tanstack")) return "query";
          if (id.includes("react-router") || id.includes("@remix-run")) return "router";
          if (["lucide-react", "sonner", "zustand", "clsx", "tailwind-merge"].some((pkg) => id.includes(pkg))) {
            return "ui";
          }
          return "vendor";
        },
      },
    },
  },
});
