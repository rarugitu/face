import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";
import { LICENCES, needLicences } from "./licences.ts";

export default defineConfig({
  plugins: [react(), needLicences()],
  build: { license: { fileName: LICENCES } },
  // While developing, the API comes from the app started with "make up".
  server: { proxy: { "/api": "http://127.0.0.1:8080" } },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test-setup.ts",
    include: ["src/**/*.test.{ts,tsx}", "*.test.ts"],
  },
});
