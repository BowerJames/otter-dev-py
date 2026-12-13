import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  // While working on the page: `npm run dev` here, and `otter-dev ui --no-open` in a project.
  server: { proxy: { "/api": "http://127.0.0.1:4747" } },
  build: {
    outDir: "../src/otter_dev/ui/static",
    emptyOutDir: true,
    chunkSizeWarningLimit: 2000,
    license: { fileName: "assets/licenses.md" },
    rolldownOptions: {
      // The same names every time: the files are committed, and the server never lets them be cached.
      output: {
        entryFileNames: "assets/page.js",
        chunkFileNames: "assets/[name].js",
        assetFileNames: "assets/[name][extname]",
      },
    },
  },
  test: { environment: "jsdom" },
});
