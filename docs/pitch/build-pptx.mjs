// Export deck.html to deck.pptx: each slide rendered at 2x and placed full-bleed, so the PowerPoint
// looks exactly like the PDF. The slide's own text goes in as alt text and speaker notes.
// Run: PPTXGENJS=/path/to/node_modules/pptxgenjs node docs/pitch/build-pptx.mjs
//   (pptxgenjs is not a project dependency: `npm install pptxgenjs` in any scratch folder)
// shortcut: slides are pictures, not editable text; rebuild natively if someone must edit in PowerPoint.
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(join(here, "../../apps/web/package.json"));
const { chromium } = require("@playwright/test");
const PptxGenJS = require(process.env.PPTXGENJS ?? "pptxgenjs");

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 2 });
await page.goto(pathToFileURL(join(here, "deck.html")).href);
const sections = page.locator("section");
const count = await sections.count();

const pres = new PptxGenJS();
pres.layout = "LAYOUT_16x9"; // 10 x 5.625 in, the deck's 16:9
pres.title = "Silp: the procurement teammate your whole site crew shares";
pres.author = "Md. Athar Jamal Makki, Ayush Sarkar, Akshad Jogi";
for (let i = 0; i < count; i++) {
  const s = sections.nth(i);
  const png = await s.screenshot();
  const title = ((await s.locator("h1, h2, .kicker").first().textContent()) ?? "").trim();
  const text = (await s.innerText()).replace(/\n{2,}/g, "\n").trim();
  const slide = pres.addSlide();
  slide.addImage({ data: "image/png;base64," + png.toString("base64"), x: 0, y: 0, w: 10, h: 5.625, altText: title });
  slide.addNotes(text);
}
await browser.close();
await pres.writeFile({ fileName: join(here, "deck.pptx") });
execFileSync("zip", ["-dq", join(here, "deck.pptx"), "*/"]); // folder entries break cloud upload (OneDrive, Drive)
console.log(`wrote deck.pptx (${count} slides)`);
