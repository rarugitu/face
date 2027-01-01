import { defineConfig, devices } from "@playwright/test";

const ONLY_PHONES = "phone.spec.ts";
const ON_PHONES = [
  ONLY_PHONES,
  "install.spec.ts",
  "movies.spec.ts",
  "polish.spec.ts",
  "similar.spec.ts",
];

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
    locale: "en-US", // the journeys look for the English texts, except for the one in Polish
  },
  projects: [
    { name: "setup", testMatch: "setup.ts", use: devices["Desktop Safari"] },
    {
      name: "chromium",
      dependencies: ["setup"],
      testIgnore: ONLY_PHONES,
      use: devices["Desktop Chrome"],
    },
    {
      name: "safari",
      dependencies: ["setup"],
      testIgnore: ONLY_PHONES,
      use: devices["Desktop Safari"],
    },
    // With the screen, the touches and the browser name of a phone.
    {
      name: "android",
      dependencies: ["setup"],
      testMatch: ON_PHONES,
      use: devices["Pixel 7"],
    },
    {
      name: "iphone",
      dependencies: ["setup"],
      testMatch: ON_PHONES,
      use: devices["iPhone 15"],
    },
  ],
});
