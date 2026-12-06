// Lighthouse accessibility audit of every page, signed in, in light and dark. Fails below 95.
// Run with the e2e server up:  PORT=8765 bash e2e/serve.sh   then   node e2e/lighthouse.mjs
import { readFileSync } from "node:fs";
import lighthouse from "lighthouse";
import { chromium } from "@playwright/test";

const base = process.env.BASE ?? "http://127.0.0.1:8765";
const key = readFileSync(new URL("./.state/key", import.meta.url), "utf8").trim();
const PORT = 9333;
const MIN = 95;
const routes = ["/", "/jobs", "/approvals", "/files", "/inventions", "/audit", "/team", "/costs", "/time"];

const context = await chromium.launchPersistentContext("", { headless: true, args: [`--remote-debugging-port=${PORT}`] });
const page = context.pages()[0] ?? (await context.newPage());
let failed = false;
for (const theme of ["light", "dark"]) {
  await page.goto(`${base}/app/`);
  await page.evaluate((t) => { localStorage.setItem("silp.theme", t); sessionStorage.clear(); }, theme);
  await page.reload();
  await page.getByLabel("API key").fill(key);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("navigation", { name: "Main" }).waitFor();
  await page.goto(`${base}/app/jobs`);
  await page.getByRole("row").nth(1).click();
  await page.getByRole("group", { name: "Plan graph" }).waitFor();
  const jobUrl = page.url();
  const urls = [...routes.map((r) => `${base}/app${r}`), jobUrl, `${jobUrl}/bids`];
  for (const url of urls) {
    const run = await lighthouse(url, { port: PORT, onlyCategories: ["accessibility"], output: "json", logLevel: "error", disableStorageReset: true, formFactor: "desktop", screenEmulation: { disabled: true } });
    // prove the page audited was the signed-in app, not the sign-in form
    const signedIn = await page.getByRole("navigation", { name: "Main" }).count();
    if (!signedIn) { console.log(`✘ ${url} was audited signed out`); failed = true; }
    const score = Math.round((run.lhr.categories.accessibility.score ?? 0) * 100);
    const bad = Object.values(run.lhr.audits).filter((a) => a.score === 0 && a.scoreDisplayMode === "binary");
    console.log(`${theme.padEnd(5)} ${String(score).padStart(3)}  ${url.replace(base, "")}${bad.length ? "  ✘ " + bad.map((a) => a.id).join(", ") : ""}`);
    if (score < MIN) failed = true;
  }
}
await context.close();
process.exit(failed ? 1 : 0);
