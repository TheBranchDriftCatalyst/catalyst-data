import { resolve } from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Library build. Everything a consuming app already has is externalised;
// only this package's own code is bundled. Types come from
// `tsc -p tsconfig.build.json` in the `build` script, not a plugin.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    sourcemap: true,
    lib: {
      entry: resolve(import.meta.dirname, "src/index.ts"),
      formats: ["es"],
      fileName: () => "data-sdk-ui.js",
      cssFileName: "styles",
    },
    rollupOptions: {
      external: [
        "react",
        "react/jsx-runtime",
        "react-dom",
        "react-dom/client",
        "@tanstack/react-query",
        /^@radix-ui\//,
        "lucide-react",
      ],
    },
  },
});
