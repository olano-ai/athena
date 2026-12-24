import { defineConfig, devices } from "@playwright/test";

// Runs against the static export (`pnpm build`), with the API mocked in each test.
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  // GitHub's runner has 2 vCPUs, where the default would be one worker; the browser waits on I/O
  // enough that two finish sooner.
  workers: process.env.CI ? 2 : undefined,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL: "http://127.0.0.1:4173", trace: "off" },
  webServer: { command: "node e2e/serve.mjs out 4173", url: "http://127.0.0.1:4173", reuseExistingServer: false },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1360, height: 900 } } },
    { name: "iphone", use: { ...devices["iPhone 13"], browserName: "chromium" } },
  ],
});
