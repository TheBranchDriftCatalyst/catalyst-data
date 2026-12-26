import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Deliberately separate from vite.config.ts: the library build runs in
// lib mode with externals, which has nothing to say about how tests run.
// Tailwind is not loaded here — `css: false` (the default) means the CSS
// import in src/index.ts is a no-op under test.
export default defineConfig({
  plugins: [react()],
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["./test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
