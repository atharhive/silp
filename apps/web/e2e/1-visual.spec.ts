import { expect, test, type Page } from "@playwright/test";
import { signIn, type Theme } from "./helpers";

/** Each page, light and dark, against a stored picture. Moving values (times, ids) are masked. */
async function shot(page: Page, name: string, theme: Theme) {
  // the live stream never goes idle, so wait for loading placeholders to go instead
  await expect(page.getByRole("status", { name: "Loading" })).toHaveCount(0);
  await page.waitForTimeout(300);
  await expect(page).toHaveScreenshot(`${name}-${theme}.png`, {
    mask: [page.locator("time"), page.locator("[data-volatile]")],
    fullPage: false,
  });
}

for (const theme of ["light", "dark"] as const) {
  test.describe(`visual, ${theme}`, () => {
    test("sign-in", async ({ page }) => {
      await page.addInitScript((t) => localStorage.setItem("silp.theme", t), theme);
      await page.goto("/app/");
      await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
      await shot(page, "login", theme);
    });

    test("pages", async ({ page }) => {
      await signIn(page, theme);
      const visit = async (name: string, path: string, ready: string) => {
        await page.goto(`/app${path}`);
        await expect(page.getByRole("heading", { name: ready, exact: true }).first()).toBeVisible();
        await shot(page, name, theme);
      };
      await visit("overview", "/", "Overview");
      await visit("jobs", "/jobs", "Jobs");
      await visit("approvals", "/approvals", "Approvals");
      await visit("files", "/files", "Files");
      await visit("inventions", "/inventions", "Inventions");
      await visit("audit", "/audit", "Audit log");
      await visit("team", "/team", "Team and roles");
      await visit("costs", "/costs", "Costs and performance");
      await visit("time", "/time", "Time machine");

      await page.goto("/app/jobs");
      await expect(page.getByRole("row").nth(1)).toBeVisible();
      await page.getByRole("row").nth(1).click();
      await expect(page.getByRole("group", { name: "Plan graph" })).toBeVisible();
      await page.waitForTimeout(400); // the graph fits itself to the view
      await shot(page, "job", theme);
      await page.getByRole("link", { name: "Compare bids" }).click();
      await expect(page.getByRole("table", { name: "Bid comparison" })).toBeVisible();
      await shot(page, "bids", theme);
    });
  });
}
