import { expect, test, type Page } from "@playwright/test";

import { expectMinFontSize, expectNoOverflow, expectTouchTargets, PHONE } from "./mobile";

/** The Net Worth tab on the made-up vaults of tests/made_up_vault.py, with a snapshot of Jan 5, 2026. */
const PORT = Number(process.env.AXIS_E2E_PORT ?? "4191");
const at = (n: number) => `http://127.0.0.1:${PORT + n}/`;
const NO_MANUAL = at(1); // no manual_accounts.csv
const UNBALANCED = at(2); // one balance changed, so the accounts do not add up
const NO_HISTORY = at(3); // no networth_history.json
const NO_TRANSACTIONS = at(4); // a snapshot saved without transactions
const NOW = new Date("2026-01-06T17:00:00Z");

async function open(page: Page, path: string) {
  await page.clock.setFixedTime(NOW);
  await page.goto(path);
  await expect(page.getByTestId("tab-net-worth")).toBeVisible();
}

/** The chart's line, one letter per point: M starts it, L goes straight to the next one. */
async function linePath(page: Page) {
  const line = page.getByTestId("trend-chart").locator("path.recharts-area-curve");
  return ((await line.getAttribute("d")) ?? "").replace(/[^A-Za-z]/g, "");
}

test("a full history: total, change, chart, groups and accounts", async ({ page }) => {
  await open(page, "/?range=ALL");
  await expect(page.getByTestId("sample-label")).toHaveCount(0);
  const card = page.getByTestId("net-worth-total");
  await expect(card).toContainText("$102,500");
  await expect(card.locator("[data-tone]")).toHaveText(/30\.57%/);
  await expect(page.getByTestId("net-worth-change")).toHaveText("Up $24,000 from $78,500 on Jan 1, 2025");
  await expect(card).toContainText("Copilot's accounts add up to its own net worth for Jan 5, 2026.");
  await expect(page.getByTestId("warning")).toHaveCount(0);
  await expect(page.getByText("before tax")).toHaveCount(1);
  // One point per day since Jan 1, 2025, joined by straight lines.
  expect(await linePath(page)).toBe(`M${"L".repeat(369)}`);

  await expect(page.getByTestId("net-worth-groups").locator("li")).toHaveText([
    "Cash$25,500",
    "Taxable Investments$45,000",
    "Employer Stock$15,000",
    "Retirement$20,000",
    "Credit Cards-$3,000",
  ]);
  const accounts = page.getByTestId("net-worth-accounts");
  await expect(accounts.locator("li")).toHaveCount(9);
  await expect(accounts).toContainText("Sample Brokerage ..0001");
  await expect(accounts).not.toContainText(/Hidden|Closed/);
  await expect(page.getByTestId("accounts-employer-stock")).toContainText("Updated by hand in Copilot");
  await expect(accounts.getByText("Updated by hand")).toHaveCount(1);
  await expect(accounts.getByTestId("sources")).toContainText("Copilot Money, balances of Jan 5, 2026");
  for (const id of ["net-worth-total", "net-worth-groups", "net-worth-moves", "net-worth-accounts"]) {
    await expect(page.getByTestId(id).locator("[data-freshness]")).toHaveText("1d ago");
  }
});

test("the range changes the chart and the comparison, and stays after a reload", async ({ page }) => {
  await open(page, "/");
  await expect(page.getByRole("tab", { name: "1M" })).toHaveAttribute("aria-selected", "true");
  expect(await linePath(page)).toHaveLength(32); // Dec 5 to Jan 5
  await page.getByRole("tab", { name: "YTD" }).click();
  await expect(page).toHaveURL("/?range=YTD");
  await expect(page.getByTestId("net-worth-change")).toHaveText("Up $750 from $101,750 on Jan 1, 2026");
  await page.reload();
  await expect(page.getByTestId("net-worth-change")).toContainText("Jan 1, 2026");
  expect(await linePath(page)).toHaveLength(5);
});

test("the change is split into lines that add up, for the picked range", async ({ page }) => {
  await open(page, "/?range=YTD");
  const card = page.getByTestId("net-worth-moves");
  await expect(card).toContainText("Jan 1, 2026 to Jan 5, 2026");
  await expect(card.locator("li")).toHaveText([
    "Money addedIncome $4,000.00, spending -$1,400.00$2,600.00",
    "Vested employer sharesShares kept, at the price on the vest date$600.00",
    "Unclassified (1)Transfers that may be a purchase, a refund or a payment to someone-$80.00",
    "Market change and anything not explained Estimate-$2,369.75",
    "Change in net worth$750.25",
  ]);
  await expect(page.getByTestId("moves-notes")).toHaveText(
    "The vault has no usable payslips for 2026, so retirement contributions are inside the market change line.",
  );
  await page.getByRole("tab", { name: "ALL" }).click();
  await expect(card.locator("li").first()).toContainText("$9,600.00");
  await expect(card.locator("li").last()).toHaveText("Change in net worth$24,000.25");
});

test("a snapshot without transactions says so and keeps the rest of the page", async ({ page }) => {
  await open(page, NO_TRANSACTIONS);
  await expect(page.getByTestId("net-worth-total")).toContainText("$102,500");
  await expect(page.getByTestId("net-worth-moves")).toContainText("This Copilot snapshot has no transactions.");
  await expect(page.getByTestId("net-worth-moves").locator("li")).toHaveCount(0);
});

test("a manual account shows its currency, dates and estimate label", async ({ page }) => {
  await open(page, "/");
  const row = page.getByTestId("accounts-cash").locator("li", { hasText: "Sample Deposit Abroad" });
  await expect(row).toContainText("EUR 400 on Dec 20, 2025, at the Sample Central Bank rate of Dec 19, 2025");
  await expect(row).toContainText("$500");
  await expect(row.getByText("Estimate", { exact: true })).toBeVisible();
  await expect(page.getByTestId("notes")).toContainText("every day of the chart include the same $500");
});

test("a missing manual file is named and Copilot's part stays", async ({ page }) => {
  await open(page, NO_MANUAL);
  const card = page.getByTestId("net-worth-total");
  await expect(card).toContainText("$102,000");
  await expect(card.getByTestId("warning")).toHaveText(
    "manual_accounts.csv is missing. The total and chart leave out the accounts Copilot does not cover.",
  );
  await expect(page.getByText("Sample Deposit Abroad")).toHaveCount(0);
});

test("balances that do not add up are reported with both figures", async ({ page }) => {
  await open(page, UNBALANCED);
  const card = page.getByTestId("net-worth-total");
  await expect(card.getByTestId("warning")).toContainText(
    "Does not add up. Copilot's accounts come to $101,000.25, but its own net worth for Jan 5, 2026 is $102,000.25: a difference of -$1,000.00.",
  );
  await expect(card).toContainText("$101,500"); // the accounts, with the manual one
  await expect(card).not.toContainText("accounts add up");
});

test("a missing history shows what is missing and no total", async ({ page }) => {
  await open(page, NO_HISTORY);
  await expect(page.getByTestId("net-worth-problem")).toContainText(
    "Cannot use the Copilot data: snapshot 2026-01-05 is missing or incomplete",
  );
  await expect(page.getByTestId("net-worth-total")).toHaveCount(0);
  await expect(page.getByTestId("net-worth-groups")).toHaveCount(0);
  await expect(page.getByTestId("net-worth-accounts").locator("li")).toHaveCount(1); // the manual account
  await expect(page.getByTestId("sample-label")).toHaveCount(0);
});

test("a day with no figure leaves a gap in the chart", async ({ page }) => {
  await page.route("**/api/net-worth", async (route) => {
    const body = await (await route.fetch()).json();
    body.history.at(-10).value = null;
    body.days_without_figure = 1;
    await route.fulfill({ json: body });
  });
  await open(page, "/");
  await expect(page.getByTestId("notes")).toContainText("Copilot has no figure for 1 day since Jan 1, 2025");
  expect(await linePath(page)).toMatch(/^ML+ML+$/);
});

test("a vault that cannot be opened shows why and no figures", async ({ page }) => {
  await page.route("**/api/net-worth", async (route) => {
    const body = await (await route.fetch()).json();
    const none = { as_of: null, total: null, check: null, manual_total: null, ranges: [], history: [], groups: [] };
    await route.fulfill({ json: { ...body, ...none, problem: "Cannot open the vault: sample" } });
  });
  await page.goto("/");
  await expect(page.getByTestId("net-worth-problem")).toContainText("Cannot open the vault: sample");
  await expect(page.locator(".axis-money-glyph")).toHaveCount(0);
});

test("a snapshot more than three days old is marked", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-01-09T17:00:00Z"));
  await page.goto("/");
  await expect(page.getByTestId("net-worth-total").locator('[data-freshness="stale"]')).toHaveText("stale · 4d ago");
});

for (const [width, height] of [
  [390, 844],
  [520, 1125],
  [1440, 900],
] as const) {
  test.describe(`${width} px`, () => {
    const phone = width < 769;
    test.use({ viewport: { width, height }, ...(phone ? PHONE : {}) });

    for (const [name, path] of [
      ["full", "/?range=ALL"],
      ["no-manual", NO_MANUAL],
      ["unbalanced", UNBALANCED],
      ["no-history", NO_HISTORY],
      ["no-transactions", NO_TRANSACTIONS],
    ] as const) {
      test(`the ${name} page fits`, async ({ page }) => {
        await open(page, path);
        await page.evaluate(() => document.fonts.ready);
        await expectNoOverflow(page);
        await expectMinFontSize(page);
        if (phone) await expectTouchTargets(page);
        await page.screenshot({ path: `e2e/screenshots/net-worth-${name}-${width}.png`, fullPage: true });
      });
    }
  });
}
