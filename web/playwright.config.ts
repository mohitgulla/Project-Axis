import { defineConfig } from "@playwright/test";

// Browser tests against the built app and the real server (axis/tower.py), on made-up data.
// Run `npm run build` first; `make check` does. Screenshots land in e2e/screenshots/.
const port = process.env.AXIS_E2E_PORT ?? "4191";
const baseURL = `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results",
  forbidOnly: Boolean(process.env.CI),
  reporter: [["list"]],
  use: {
    baseURL,
    timezoneId: "America/New_York",
    locale: "en-US",
    channel: "chromium", // the full browser, so there is one download
  },
  webServer: {
    command: `uv run python -m axis.tower --port ${port}`,
    cwd: "..",
    url: `${baseURL}/api/health`,
    reuseExistingServer: false,
  },
});
