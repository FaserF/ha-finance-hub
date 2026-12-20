import { defineConfig } from "vite";
import { compression } from "vite-plugin-compression2";
import { haRepoMetaPlugin } from "@faserf/ha-ui/vite-repo-meta";

export default defineConfig({
  base: "/api/finance_hub/static/pwa/",
  publicDir: "pwa/public",
  build: {
    outDir: "../custom_components/finance_hub/static/pwa",
    emptyOutDir: true,
    target: "es2021",
    lib: {
      entry: "pwa/src/main.ts",
      formats: ["es"],
      fileName: () => "finance-hub-pwa.js",
    },
    rollupOptions: { output: { chunkFileNames: "chunks/[name]-[hash].js" } },
  },
  plugins: [
    haRepoMetaPlugin(),
    compression({ algorithm: "gzip", exclude: [/\.(br|gz)$/] }),
    compression({ algorithm: "brotliCompress", exclude: [/\.(br|gz)$/] }),
  ],
});
