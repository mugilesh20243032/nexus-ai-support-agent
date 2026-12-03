import { defineConfig, devices } from "@playwright/test";

// Runs against the real stack (real model): generous timeouts, one worker so runs don't compete for the GPU.
export default defineConfig({
  testDir: "./tests",
  timeout: 240_000,
  expect: { timeout: 120_000 },
  workers: 1,
  retries: 0,
  reporter: [["list"], ["html", { outputFolder: "artifacts/report", open: "never" }]],
  outputDir: "artifacts/results",
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:4101",
    viewport: { width: 1440, height: 900 },
    video: "on",
    screenshot: "on",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
});
