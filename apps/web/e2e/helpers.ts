import { readFileSync } from "node:fs";
import { expect, type Page } from "@playwright/test";

export const adminKey = (): string => readFileSync(new URL("./.state/key", import.meta.url), "utf8").trim();

export type Theme = "light" | "dark";

/** Sign in through the real form, in the given theme. */
export async function signIn(page: Page, theme: Theme = "light"): Promise<void> {
  // set once, so a later reload keeps whatever the person chose in between
  await page.addInitScript((t) => localStorage.getItem("silp.theme") ?? localStorage.setItem("silp.theme", t), theme);
  await page.goto("/app/");
  await page.getByLabel("API key").fill(adminKey());
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
}

/** Time, ids and money that move between runs are hidden from the pixel comparison. */
export const volatile = (page: Page) => [page.locator("time"), page.locator("[data-volatile]")];
