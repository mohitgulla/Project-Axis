import { expect, test, type Page } from "@playwright/test";

import { expectMinFontSize, expectNoOverflow, expectTouchTargets, PHONE } from "./mobile";

/** The Projection screen on the made-up vaults of tests/made_up_vault.py, with balances of Jan 5, 2026. */
const PORT = Number(process.env.AXIS_E2E_PORT ?? "4191");
const at = (n: number) => `http://127.0.0.1:${PORT + n}/projection`;
const NOT_ALL = at(1); // no goals.csv or unvested_shares.csv
const BROKEN = at(2); // an assumption that cannot be read
const NO_TRANSACTIONS = at(4);

async function open(page: Page, path = "/projection") {
  await page.clock.setFixedTime(new Date("2026-01-06T17:00:00Z"));
  await page.goto(path);
  await expect(page.getByTestId("tab-projection")).toBeVisible();
}

test("it opens from Net Worth, on a screen of its own", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("net-worth-total")).toBeVisible();
  await expect(page.getByText(/Projected|Middle case/)).toHaveCount(0);
  await page.getByTestId("net-worth-total").getByRole("link", { name: "Projection" }).click();
  await expect(page).toHaveURL("/projection");
  await expect(page.getByRole("heading", { level: 1, name: "Projection" })).toBeVisible();
  await expect(page.getByTestId("net-worth-total")).toHaveCount(0);
  await expect(page.getByTestId("sample-label")).toHaveCount(0);
  await page.getByTestId("projection-result").getByRole("link", { name: "Net Worth" }).click();
  await expect(page).toHaveURL("/");
});

test("the three cases, the goal and what each is made of", async ({ page }) => {
  await open(page);
  const body = await (await page.request.get("/api/projection")).json();
  const dollars = (v: string) => `$${Math.round(Number(v)).toLocaleString("en-US")}`;
  const last = body.history.at(-1);
  const result = page.getByTestId("projection-result");
  await expect(result).toContainText(
    `Middle case on Dec 31, 2028. Low ${dollars(last.low)}, high ${dollars(last.high)}.`,
  );
  await expect(result).toContainText(dollars(last.middle));
  await expect(result.locator("path.recharts-line-curve")).toHaveCount(2);

  const rows = page.getByTestId("projection-goal").locator("li");
  const [low, middle, high] = body.goals[0].cases;
  await expect(page.getByTestId("projection-goal")).toContainText("$145,000 by Dec 31, 2027");
  await expect(rows).toHaveText([
    `LowShort by ${dollars(low.gap)}${dollars(low.value)}`,
    `MiddleShort by ${dollars(middle.gap)}${dollars(middle.value)}`,
    `HighReaches it${dollars(high.value)}`,
  ]);

  const lines = page.getByTestId("projection-lines");
  await expect(lines.locator("tbody tr")).toHaveCount(8);
  await expect(lines.locator("tbody tr").last()).toHaveText(
    `Net worth${dollars(last.low)}${dollars(last.middle)}${dollars(last.high)}`,
  );
  await lines.getByRole("tab", { name: "Through 2027" }).click();
  await expect(page).toHaveURL("/projection?through=2027");
  await expect(lines.locator("tbody tr").last()).toContainText(dollars(middle.value));
});

test("every assumption shows its reason, and every card is an estimate", async ({ page }) => {
  await open(page);
  const card = page.getByTestId("projection-assumptions");
  await expect(card.locator("tbody tr")).toHaveCount(10);
  await expect(card.locator("tbody tr").first()).toHaveText("Investments and retirement-10%5%10%");
  await expect(card).toContainText("sample forecast");
  await expect(page.getByTestId("projection-figures")).toContainText("Take-home pay, a year");
  await expect(page.getByTestId("projection-left-out").locator("li")).toHaveCount(4);
  await expect(page.getByText("Estimate", { exact: true })).toHaveCount(5);
});

test("a missing goal and missing unvested shares are named", async ({ page }) => {
  await open(page, NOT_ALL);
  await expect(page.getByTestId("projection-goal")).toContainText("goals.csv is missing");
  await expect(page.getByTestId("projection-goal").locator(".axis-money-glyph")).toHaveCount(0);
  await expect(page.getByTestId("projection-left-out")).toContainText("unvested_shares.csv is missing");
  await expect(page.getByTestId("projection-lines")).not.toContainText("Vested shares");
  await expect(page.getByTestId("projection-result")).toContainText("Middle case");
});

for (const [name, path, problem] of [
  ["an assumption that cannot be read", BROKEN, "projection_assumptions.csv row 1: cannot read low"],
  ["no transactions", NO_TRANSACTIONS, "so pay and spending are missing"],
] as const) {
  test(`${name}: the reason and no figures`, async ({ page }) => {
    await open(page, path);
    await expect(page.getByTestId("projection-problem")).toContainText(problem);
    await expect(page.locator(".axis-money-glyph")).toHaveCount(0);
  });
}

for (const [width, height] of [
  [390, 844],
  [520, 1125],
  [1440, 900],
] as const) {
  for (const theme of ["dark", "light"] as const) {
    test.describe(`${width} px ${theme}`, () => {
      const phone = width < 769;
      test.use({ viewport: { width, height }, ...(phone ? PHONE : {}) });

      for (const [name, path] of [
        ["full", "/projection"],
        ["not-all", NOT_ALL],
        ["broken", BROKEN],
      ] as const) {
        test(`the ${name} page fits`, async ({ page }) => {
          await page.addInitScript((t) => localStorage.setItem("axis.theme", t), theme);
          await open(page, path);
          await page.evaluate(() => document.fonts.ready);
          await expectNoOverflow(page);
          await expectMinFontSize(page);
          if (phone) await expectTouchTargets(page);
          await page.screenshot({ path: `e2e/screenshots/projection-${name}-${width}-${theme}.png`, fullPage: true });
        });
      }
    });
  }
}
