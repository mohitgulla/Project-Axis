import { expect, test, type Page } from "@playwright/test";

import { expectMinFontSize, expectNoOverflow, expectTouchTargets, PHONE } from "./mobile";

/** The Taxes tab on the made-up vaults of tests/made_up_vault.py, saved on Jan 5, 2026. */
const GAPS = `http://127.0.0.1:${Number(process.env.AXIS_E2E_PORT ?? "4191") + 1}`;
const NOW = new Date("2026-01-06T17:00:00Z");

const CARDS = [
  "tax-summary",
  "tax-key-dates",
  "tax-gains",
  "tax-lines",
  "tax-wash-sales",
  "tax-dont-buy",
  "tax-full",
  "tax-open-items",
];

async function open(page: Page, path: string) {
  await page.clock.setFixedTime(NOW);
  await page.goto(path);
  await expect(page.getByTestId("tab-taxes")).toBeVisible();
}

test("a full year shows each file's figures, date and estimate label", async ({ page }) => {
  await open(page, "/taxes");
  await expect(page.getByRole("tab", { name: "2026" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("sample-label")).toHaveCount(0);

  const summary = page.getByTestId("tax-summary");
  await expect(summary.locator('[data-kind="total"]')).toHaveText([
    /First sample total.*-\$8,000/,
    /Total with the sample roll.*-\$5,500/,
  ]);
  await expect(summary).toContainText("Total tax$12,345$4,321");
  await expect(summary).toContainText("Balance due (+) or refund (-)$345-$79");
  await expect(summary.getByTestId("notes")).toHaveCount(0);

  const lines = page.getByTestId("tax-lines").locator("li");
  await expect(lines).toHaveCount(5);
  await expect(lines.nth(3)).toContainText("Sample option roll $2,500");
  await expect(lines.nth(3)).toContainText("only if it counts as a wash sale");
  await expect(page.getByTestId("tax-lines").getByText("Running total")).toHaveCount(2);

  const gains = page.getByTestId("tax-gains");
  await expect(gains.getByTestId("gains-row")).toHaveCount(2);
  await expect(gains.getByTestId("gains-row").first()).toContainText("2026, First sample total");
  await expect(gains.getByTestId("gains-row").last()).toContainText("2026, another version in the file");
  await expect(gains.getByTestId("gains-row").last()).toContainText("Wash-sale adjustmentsMissing");
  await expect(gains.getByTestId("gains-filed")).toContainText("As filed");
  await expect(gains.getByTestId("gains-filed")).toContainText("Net$2,000");
  await expect(gains.getByTestId("notes")).toHaveText("No split by term or carryover for: Total with the sample roll");

  const wash = page.getByTestId("tax-wash-sales");
  await expect(wash.locator("li")).toHaveCount(2);
  await expect(wash).toContainText("Likelihood: medium (different strike)");
  const windows = page.getByTestId("tax-dont-buy").locator("li");
  await expect(windows).toHaveText([/SMPLA.*Feb 1, 2020Window ended/, /SMPLB.*Jan 29, 2099Last day/]);

  const full = page.getByTestId("tax-full-lines").locator("li");
  await expect(full).toHaveCount(8);
  await expect(full.nth(6)).toHaveText("Sample investment tax$7—");
  await page.getByTestId("tax-full-lines-more").click();
  await expect(full).toHaveCount(10);

  await expect(page.getByTestId("tax-open-items").locator("li")).toHaveText([/^2\. /, /^3\. /, /^1\. .*Settled/]);
  await expect(page.getByTestId("tax-key-dates")).toContainText("Dec 31, 2099");

  for (const card of CARDS) {
    await expect(page.getByTestId(card).getByTestId("sources")).toContainText("saved Jan 5, 2026");
    await expect(page.getByTestId(card).locator("[data-freshness]")).toHaveText("1d ago");
  }
  for (const card of ["tax-summary", "tax-lines", "tax-wash-sales", "tax-full"]) {
    await expect(page.getByTestId(card).locator("header").getByText("Estimate", { exact: true })).toBeVisible();
  }
});

test("figures not updated for three weeks are marked", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-02-05T17:00:00Z"));
  await page.goto("/taxes");
  await expect(page.getByTestId("tax-summary").locator('[data-freshness="stale"]')).toHaveText("stale · 31d ago");
});

test("an empty year says what each part is waiting for", async ({ page }) => {
  await open(page, "/taxes");
  await page.getByRole("tab", { name: "2027" }).click();
  await expect(page).toHaveURL("/taxes?year=2027");
  const waits = {
    "tax-summary": "Waiting for the first 2027 capital gains estimate: tax/2027/estimate.csv",
    "tax-lines": "Waiting for the first 2027 capital gains estimate: tax/2027/estimate.csv",
    "tax-gains": "Waiting for a 2027 row in library/derived/tax/capital_gains_by_year.csv",
    "tax-wash-sales": "Waiting for the first 2027 wash-sale check: library/derived/tax/wash_sales_2027.csv",
    "tax-full": "Waiting for the first 2027 full tax estimate: library/derived/tax/tax_estimate_2027.csv",
    "tax-open-items": "Waiting for the 2027 list of open items: tax/2027/open_items.csv",
  };
  for (const [card, text] of Object.entries(waits)) {
    await expect(page.getByTestId(card).getByTestId("notes")).toContainText(text);
    if (card !== "tax-gains") await expect(page.getByTestId(card).locator(".axis-money-glyph")).toHaveCount(0);
  }
  await expect(page.getByTestId("gains-filed")).toContainText("2025, to compare");
  await expect(page.getByTestId("tax-key-dates")).toContainText("Apr 15, 2027");
  await page.reload();
  await expect(page.getByRole("tab", { name: "2027" })).toHaveAttribute("aria-selected", "true");
});

test("a missing or damaged file leaves its figures out and the rest stays", async ({ page }) => {
  await open(page, `${GAPS}/taxes`);
  const wash = page.getByTestId("tax-wash-sales");
  await expect(wash).toContainText("Waiting for the first 2026 wash-sale check: library/derived/tax/wash_sales_2026.csv");
  await expect(wash.locator(".axis-money-glyph")).toHaveCount(0);
  const lines = page.getByTestId("tax-lines");
  await expect(lines).toContainText("Cannot use estimate.csv row 3: cannot read amount");
  await expect(lines.locator(".axis-money-glyph")).toHaveCount(0);
  const summary = page.getByTestId("tax-summary");
  await expect(summary).toContainText("Cannot use estimate.csv row 3");
  await expect(summary).toContainText("Total tax$12,345$4,321");
  await expect(page.getByTestId("tax-dont-buy").locator("li")).toHaveCount(2);
  // Without the running totals there is nothing to match the rows by term with.
  await expect(page.getByTestId("gains-row").locator("h3")).toHaveText(["2026", "2026"]);
});

test("a vault that cannot be opened shows why and no figures", async ({ page }) => {
  const body = { sample: false, as_of: null, cadence_s: 1, open_year: 2026, years: [], problem: "Cannot open the vault: sample" };
  await page.route("**/api/taxes", (r) => r.fulfill({ json: body }));
  await page.goto("/taxes");
  await expect(page.getByTestId("tax-problem")).toContainText("Cannot open the vault: sample");
  await expect(page.locator(".axis-money-glyph")).toHaveCount(0);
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
      ["full", "/taxes"],
      ["empty", "/taxes?year=2027"],
      ["gaps", `${GAPS}/taxes`],
    ] as const) {
      test(`the ${name} page fits`, async ({ page }) => {
        await open(page, path);
        const more = page.getByRole("button", { name: /^Show \d+ more/ });
        while (await more.count()) await more.first().click();
        for (const source of await page.locator("details > summary").all()) await source.click();
        await page.evaluate(() => document.fonts.ready);
        await expectNoOverflow(page);
        await expectMinFontSize(page);
        if (phone) await expectTouchTargets(page);
        await page.evaluate(() => window.scrollTo(0, 0));
        await page.screenshot({ path: `e2e/screenshots/taxes-${name}-${width}.png`, fullPage: true });
      });
    }
  });
}
