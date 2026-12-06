import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

test.describe.configure({ mode: "serial" });

test("a wrong key is refused and a right one signs in", async ({ page }) => {
  await page.goto("/app/");
  await page.getByLabel("API key").fill("silp_not_a_real_key");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await signIn(page);
  await expect(page.getByRole("heading", { name: "Overview", exact: true })).toBeVisible();
});

test("the job shows its plan, and a step shows its sources", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Jobs", exact: true }).click();
  await expect(page.getByRole("row").nth(1)).toBeVisible();
  await page.getByRole("row").nth(1).click();
  const graph = page.getByRole("group", { name: "Plan graph" });
  await expect(graph.getByText("bom_extractor")).toBeVisible();
  await graph.getByText("bom_extractor").click();
  const panel = page.getByRole("complementary", { name: "Step bom_extractor" });
  await expect(panel).toBeVisible();
  await expect(panel.getByRole("button", { name: /Source 1/ }).first()).toBeVisible();
  await page.getByRole("list", { name: "Job timeline" }).getByRole("listitem").first().click();
});

test("an uploaded spreadsheet previews as a table", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Files" }).click();
  await page.getByRole("table", { name: "Documents" }).getByText("boq.csv").click();
  const preview = page.getByRole("table", { name: "File preview" });
  await expect(preview).toBeVisible();
  await expect(preview).toContainText("TMT");
});

test("the bid comparison recommends the only complete bid and downloads as a spreadsheet", async ({ page }) => {
  await signIn(page);
  await page.goto("/app/jobs");
  await expect(page.getByRole("row").nth(1)).toBeVisible();
  await page.getByRole("row").nth(1).click();
  await page.getByRole("link", { name: "Compare bids" }).click();
  const table = page.getByRole("table", { name: "Bid comparison" });
  await expect(table.getByText("Recommended")).toBeVisible();
  await expect(table.getByText("Not quoted").first()).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download XLSX" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.xlsx$/);
});

test("the purchase order is approved in two steps, in order", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: /Approvals/ }).click();
  const first = page.getByRole("article").first();
  await expect(first).toContainText("Issue PO");
  await first.getByRole("button", { name: "Approve" }).click();
  // the project manager's step is decided; the finance step now waits on its own card
  await expect(page.getByRole("article").first()).not.toContainText("Waiting for the earlier step", { timeout: 15_000 });
  await expect(page.getByText("1 of 2")).toHaveCount(0);
});

test("changing a limit takes effect and is shown as saved", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Team and roles" }).click();
  const pm = page.getByLabel("Project manager limit (₹)");
  await pm.fill("100000");
  await page.getByRole("button", { name: "Save limits" }).click();
  await expect(page.getByText(/The limits now in force are ₹1,00,000/)).toBeVisible();
});

test("the audit log records what was just done and exports as CSV", async ({ page }) => {
  await signIn(page);
  await page.goto("/app/audit");
  await expect(page.getByRole("list", { name: "Audit events" })).toContainText("policy");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export CSV" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.csv$/);
});

test("the time machine moves the clock forward", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Time machine" }).click();
  const before = await page.locator("[aria-live=polite]").first().innerText();
  await page.getByRole("button", { name: "+1 day" }).click();
  await expect(page.locator("[aria-live=polite]").first()).not.toHaveText(before);
});

test("the theme can be switched and is remembered", async ({ page }) => {
  await signIn(page, "light");
  await page.keyboard.press("Control+k");
  await page.getByRole("option", { name: "Change theme" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

test("an invented skill is reviewed, tested in the sandbox and approved", async ({ page }) => {
  await signIn(page);
  await page.goto("/app/inventions");
  await page.getByText("bar_bending_weights").first().click();
  await expect(page.getByText("No findings.")).toBeVisible();
  await expect(page.getByText("3 of 3 passed")).toBeVisible();
  await page.getByRole("button", { name: "Approve and activate" }).click();
  await expect(page.getByText(/^Approved/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve and activate" })).toHaveCount(0);
});
