import { expect, test, type Page } from "@playwright/test";

import { expectMinFontSize, expectNoOverflow, expectTouchTargets, PHONE } from "./mobile";

const SIZES = [
  { width: 390, height: 844, layout: "mobile" },
  { width: 520, height: 1125, layout: "mobile" },
  { width: 1440, height: 900, layout: "desktop" },
] as const;
const THEMES = ["dark", "light"] as const;
const TABS = [
  { path: "/", name: "Net Worth", slug: "net-worth", sample: false }, // reads the vault; more in net-worth.spec.ts
  { path: "/investments", name: "Investments", slug: "investments", sample: true },
  { path: "/taxes", name: "Taxes", slug: "taxes", sample: false }, // reads the vault; more in taxes.spec.ts
  { path: "/credit-cards", name: "Credit Cards", slug: "credit-cards", sample: true },
  { path: "/ops", name: "Ops", slug: "ops", sample: true },
] as const;

/** Sample data is always labelled, and data from the vault never is. */
async function expectLabel(page: Page, sample: boolean) {
  const label = page.getByTestId("sample-label");
  if (sample) await expect(label).toBeInViewport({ ratio: 1 });
  else await expect(label).toHaveCount(0);
}

async function setTheme(page: Page, theme: string) {
  await page.addInitScript((t) => localStorage.setItem("axis.theme", t), theme);
}

for (const size of SIZES) {
  for (const theme of THEMES) {
    test.describe(`${size.width} px ${theme}`, () => {
      const phone = size.layout === "mobile";
      test.use({ viewport: { width: size.width, height: size.height }, ...(phone ? PHONE : {}) });

      test("opens on Net Worth and every tab fits and is labelled", async ({ page }) => {
        const problems: string[] = [];
        page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
        page.on("pageerror", (e) => problems.push(e.message));
        await setTheme(page, theme);
        await page.goto("/");
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await expect(page.locator("[data-layout]")).toHaveAttribute("data-layout", size.layout);
        const nav = page.getByRole("navigation", { name: "Main" });
        await expect(nav.getByRole("link")).toHaveText(TABS.map((t) => t.name));

        for (const tab of TABS) {
          if (tab.path !== "/") await nav.getByRole("link", { name: tab.name }).click();
          await expect(page).toHaveURL(tab.path);
          await expect(page.getByRole("heading", { level: 1, name: tab.name })).toBeVisible();
          await expect(page.getByTestId(`tab-${tab.slug}`)).toBeVisible();
          await expectLabel(page, tab.sample);
          await page.evaluate(() => document.fonts.ready);
          await expectNoOverflow(page);
          await expectMinFontSize(page);
          if (phone) await expectTouchTargets(page);
          await page.screenshot({ path: `e2e/screenshots/${tab.slug}-${size.width}-${theme}.png` });
          // The label and the tab bar stay on screen, and the last card clears the tab bar.
          await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
          await expectLabel(page, tab.sample);
          if (phone) {
            const last = await page.locator(".axis-card").last().boundingBox();
            const bar = await nav.boundingBox();
            expect(last!.y + last!.height).toBeLessThanOrEqual(bar!.y);
          }
        }
        expect(problems).toEqual([]);
      });

      test("shared components fit", async ({ page }) => {
        await setTheme(page, theme);
        await page.goto("/components");
        await expect(page.locator("[data-story]")).toHaveCount(9);
        await expectNoOverflow(page);
        await expectMinFontSize(page);
        if (phone) await expectTouchTargets(page, "main");
        await page.getByTestId("capped-more").click();
        await expect(page.getByTestId("capped").locator("li")).toHaveCount(11);
        await page.getByRole("button", { name: "About change" }).click();
        await expect(page.getByRole("tooltip")).toBeInViewport({ ratio: 1 });
        await expectNoOverflow(page);
      });
    });
  }
}

test("the theme follows the system until it is chosen, then stays", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByTestId("theme-toggle").click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

test("a tablet gets the icon rail", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto("/");
  await expect(page.locator("[data-layout]")).toHaveAttribute("data-layout", "tablet");
  await expect(page.getByRole("navigation").getByRole("link", { name: "Taxes" })).toBeVisible();
  await expectNoOverflow(page);
});

test("only this server is asked, and only with GET", async ({ page, baseURL }) => {
  const asked = new Set<string>();
  page.on("request", (r) => asked.add(`${r.method()} ${new URL(r.url()).origin}`));
  for (const tab of TABS) {
    await page.goto(tab.path);
    await expect(page.getByTestId(`tab-${tab.slug}`)).toBeVisible();
  }
  expect([...asked]).toEqual([`GET ${baseURL}`]);
});

test("when the server stops, the last figures stay and the app says so", async ({ page }) => {
  await page.clock.install();
  await page.goto("/");
  await expect(page.getByTestId("tab-net-worth")).toBeVisible();
  await page.route("**/api/**", (r) => r.abort());
  await page.clock.runFor(65_000); // past one refresh and its retry
  await expect(page.getByText("Not updating")).toBeVisible();
  await expect(page.getByTestId("tab-net-worth")).toBeVisible();
  await page.getByRole("link", { name: "Taxes" }).click();
  await page.clock.runFor(5_000);
  await expect(page.getByText("Could not load this tab")).toBeVisible();
});

test("old data is marked", async ({ page }) => {
  await page.goto("/ops");
  await expect(page.locator('[data-freshness="stale"]')).toHaveText("stale · 6d ago");
});

test("Home Screen: name, icon, full screen and safe areas", async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const meta = (name: string) => page.locator(`meta[name="${name}"]`);
  await expect(meta("apple-mobile-web-app-title")).toHaveAttribute("content", "Axis Tower");
  await expect(meta("apple-mobile-web-app-capable")).toHaveAttribute("content", "yes");
  await expect(meta("viewport")).toHaveAttribute("content", /viewport-fit=cover/);
  await expect(page.locator('link[rel="apple-touch-icon"]')).toHaveAttribute("href", "/apple-touch-icon.png");
  const manifest = await (await request.get("/manifest.webmanifest")).json();
  expect(manifest).toMatchObject({ name: "Axis Tower", display: "standalone", start_url: "/" });
  for (const icon of manifest.icons) {
    const res = await request.get(icon.src);
    expect(res.headers()["content-type"]).toBe(icon.type);
  }

  // iOS blurs the top of the page if this tag is set, or if the top edge has no solid header.
  await expect(meta("apple-mobile-web-app-status-bar-style")).toHaveCount(0);
  await expect(page.getByTestId("tab-net-worth")).toBeVisible();
  const top = await page.evaluate(() => {
    const header = document.elementFromPoint(innerWidth / 2, 4)?.closest("header");
    if (!header) return null;
    const style = getComputedStyle(header);
    const box = header.getBoundingClientRect();
    return { position: style.position, color: style.backgroundColor, filter: style.backdropFilter, y: box.y, width: box.width, tall: box.height > 10 };
  });
  expect(top).toEqual({ position: "sticky", color: expect.stringMatching(/^rgb\(/), filter: "none", y: 0, width: 390, tall: true });

  // Chromium has no notch, so set the space an iPhone reports.
  await expect(page.getByTestId("tab-net-worth")).toBeVisible();
  await page.evaluate(() => {
    document.documentElement.style.setProperty("--safe-t", "47px");
    document.documentElement.style.setProperty("--safe-b", "34px");
    window.scrollTo(0, 200);
  });
  const header = await page.locator("header").first().boundingBox();
  expect(header!.y).toBe(47);
  const link = await page.getByRole("link", { name: "Ops" }).boundingBox();
  expect(link!.y + link!.height).toBeLessThanOrEqual(844 - 34);
});
