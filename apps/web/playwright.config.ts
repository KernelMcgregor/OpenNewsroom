import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "tests",
  fullyParallel: true,
  reporter: "list",
  use: {
    baseURL: "http://localhost:3211",
    ...devices["Desktop Chrome"],
    viewport: { width: 1440, height: 900 },
  },
  webServer: {
    // Its own port, never reused: another app on a common port must not answer the tests.
    command: "pnpm build && pnpm exec next start --port 3211",
    url: "http://localhost:3211/styleguide",
    reuseExistingServer: false,
    timeout: 180_000,
  },
});
