import { defineConfig, devices } from "@playwright/test";

/** Whole journeys in real browsers. deploy/smoke-test.sh starts an empty app for them. */
export default defineConfig({
  testDir: "journeys",
  forbidOnly: true,
  // All journeys share one app and one account, so one failure can make the others fail too.
  workers: 1,
  maxFailures: 1,
  reporter: "list",
  timeout: 20_000,
  use: {
    baseURL: process.env.FACE_ADDRESS ?? "http://127.0.0.1:18080",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "setup", testMatch: "setup.ts", use: devices["Desktop Safari"] },
    {
      name: "chromium",
      dependencies: ["setup"],
      use: devices["Desktop Chrome"],
    },
    { name: "safari", dependencies: ["setup"], use: devices["Desktop Safari"] },
  ],
});
