import { defineConfig } from "@playwright/test";

// Browser tests against the built app and the real server (axis/tower.py), on made-up data.
// Run `npm run build` first; `make check` does. Screenshots land in e2e/screenshots/.
// Each extra server has a vault with something missing or damaged.
const SNAPSHOT = "library/snapshots/copilot/2026-01-05";
const port = Number(process.env.AXIS_E2E_PORT ?? "4191");
const baseURL = `http://127.0.0.1:${port}`;
const server = (at: number, files = "") => ({
  command: `uv run python tests/made_up_vault.py ${at} ${files}`,
  cwd: "..",
  url: `http://127.0.0.1:${at}/api/health`,
  reuseExistingServer: false,
});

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
  webServer: [
    server(port),
    server(port + 1, "library/derived/tax/wash_sales_2026.csv broken:tax/2026/estimate.csv manual_accounts.csv goals.csv unvested_shares.csv"),
    server(port + 2, `broken:${SNAPSHOT}/accounts.json broken:projection_assumptions.csv`),
    server(port + 3, `${SNAPSHOT}/networth_history.json`),
    server(port + 4, `${SNAPSHOT}/transactions.json`),
  ],
});
