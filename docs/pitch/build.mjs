// Export deck.html to deck.pdf with the Playwright that apps/web already installs.
// Run: node docs/pitch/build.mjs   (after `make web-install`)
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { chromium } = createRequire(join(here, "../../apps/web/package.json"))("@playwright/test");
const browser = await chromium.launch();
const page = await browser.newPage();
await page.goto(pathToFileURL(join(here, "deck.html")).href);
await page.pdf({ path: join(here, "deck.pdf"), width: "1280px", height: "720px", printBackground: true });
await browser.close();
console.log("wrote deck.pdf");
