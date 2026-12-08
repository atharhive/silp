// Records the product demo: a scripted walk through the real app on a live stack, with a cursor,
// burned-in captions and explainer cards. Needs the stack from prepare.sh. Output: out/raw.webm
// and out/timeline.json (when each scene started), which assemble.sh uses to place the voice.
//   node docs/video/record.mjs   (env: BASE, KEY_FILE, DURATIONS, PROJECT)
import { createRequire } from "node:module";
import { readFileSync, writeFileSync, mkdirSync, readdirSync, renameSync, existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "../..");
const { chromium } = createRequire(join(root, "apps/web/package.json"))("@playwright/test");

const BASE = process.env.BASE ?? "http://127.0.0.1:8790";
const KEY = readFileSync(process.env.KEY_FILE ?? join(here, "out/key"), "utf8").trim();
const narration = JSON.parse(readFileSync(join(here, "narration.json"), "utf8"));
const durations = existsSync(process.env.DURATIONS ?? join(here, "out/durations.json"))
  ? JSON.parse(readFileSync(process.env.DURATIONS ?? join(here, "out/durations.json"), "utf8"))
  : {};
const estimate = (t) => t.split(/\s+/).length / 2.35; // seconds, until real audio exists
const PAD = 0.6;
const CARDS = pathToFileURL(join(here, "cards.html")).href;
const QUOTES = ["acme_steel.xlsx", "budget_bars.pdf", "city_supply.xlsx"].map((f) => join(root, "data/samples/quotes", f));

const PLAN_TEXT = "Read the BOQ, find TMT steel and cement vendors near Baner, Pune, and send them the RFQ. Needed by 15 Jan 2027.";
const COMPARE_TEXT = "Read the BOQ and the three uploaded quotes, compare them on landed cost, check lead times against 15 Jan 2027, then draft and issue the PO to Baner, Pune.";
const FORGE_TEXT = "Convert a rebar schedule (mark, diameter in mm, length in m, count) into weight per mark and total, in kg and tonnes. Weight per metre = d squared / 162.";

const INIT = `
(() => {
  const css = document.createElement("style");
  css.textContent = \`
   #__cur{position:fixed;z-index:2147483647;pointer-events:none;width:26px;height:26px;left:0;top:0;transform:translate(-4px,-3px);transition:none}
   #__cur svg{filter:drop-shadow(0 2px 3px rgba(0,0,0,.6))}
   .__rip{position:fixed;z-index:2147483646;pointer-events:none;border:3px solid #F59E0B;border-radius:50%;width:14px;height:14px;margin:-7px 0 0 -7px;animation:__r .55s ease-out forwards}
   @keyframes __r{to{transform:scale(4.2);opacity:0}}
   #__cap{position:fixed;z-index:2147483645;left:0;right:0;bottom:34px;display:flex;justify-content:center;pointer-events:none}
   #__cap span{background:rgba(2,6,23,.86);color:#F8FAFC;font:600 31px/1.35 Inter,"Helvetica Neue",Arial,sans-serif;padding:12px 26px;border-radius:10px;max-width:1280px;text-align:center;border:1px solid #334155}
   #__cap span:empty{display:none}\`;
  const mount = () => {
    if (document.getElementById("__cap")) return;
    document.head.appendChild(css);
    const cap = document.createElement("div"); cap.id = "__cap"; cap.innerHTML = "<span></span>";
    const cur = document.createElement("div"); cur.id = "__cur";
    cur.innerHTML = '<svg width="26" height="26" viewBox="0 0 24 24"><path d="M3 2l7 18 2.6-7.4L20 10z" fill="#fff" stroke="#0F172A" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    document.body.append(cap, cur);
    cap.firstChild.textContent = window.name.startsWith("cap:") ? window.name.slice(4) : "";
    const p = JSON.parse(sessionStorage.getItem("__cursor") ?? "[800,450]"); cur.style.left = p[0] + "px"; cur.style.top = p[1] + "px";
  };
  document.addEventListener("DOMContentLoaded", mount); if (document.body) mount();
  addEventListener("mousemove", (e) => { const c = document.getElementById("__cur"); if (c) { c.style.left = e.clientX + "px"; c.style.top = e.clientY + "px"; sessionStorage.setItem("__cursor", JSON.stringify([e.clientX, e.clientY])); } }, true);
  addEventListener("mousedown", (e) => { const r = document.createElement("div"); r.className = "__rip"; r.style.left = e.clientX + "px"; r.style.top = e.clientY + "px"; document.body.appendChild(r); setTimeout(() => r.remove(), 700); }, true);
  window.__caption = (t) => { window.name = "cap:" + t; const s = document.querySelector("#__cap span"); if (s) s.textContent = t; };
})();`;

mkdirSync(join(here, "out/shots"), { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
mkdirSync(join(here, "out"), { recursive: true });
const browser = await chromium.launch({ args: ["--force-device-scale-factor=1"] });
const context = await browser.newContext({ viewport: { width: 1600, height: 900 }, recordVideo: { dir: join(here, "out/video"), size: { width: 1600, height: 900 } } });
await context.addInitScript(INIT);
await context.addInitScript(() => { try { localStorage.getItem("silp.theme") ?? localStorage.setItem("silp.theme", "dark"); } catch {} });
// On a shared instance (several projects) pin the one prepared for the recording.
if (process.env.PROJECT) await context.addInitScript((id) => { try { localStorage.setItem("silp.project", id); } catch {} }, process.env.PROJECT);
const page = await context.newPage();
const t0 = Date.now();
const timeline = [];
const setCaption = (t) => page.evaluate((x) => window.__caption?.(x), t).catch(() => {});

function chunks(text) {
  const words = text.split(/\s+/);
  const out = [];
  let cur = [];
  for (const w of words) {
    cur.push(w);
    if ((/[.,;:?!]$/.test(w) && cur.length >= 5) || cur.length >= 11) { out.push(cur.join(" ")); cur = []; }
  }
  if (cur.length) out.push(cur.join(" "));
  return out;
}

let factor = 1; // >1 while a model wait is being sped up in the final cut
async function scene(id, actions) {
  const line = narration.find((n) => n.id === id);
  const dur = durations[id] ?? estimate(line.text);
  const start = Date.now();
  timeline.push({ id, start_ms: start - t0 });
  console.log(`scene ${id} (${dur.toFixed(1)}s)`);
  const parts = chunks(line.text);
  const total = parts.reduce((a, p) => a + p.length, 0);
  const ends = [];
  let acc = 0;
  for (const p of parts) { acc += p.length; ends.push(acc / total); }
  // time as the viewer will see it: stretches that are sped up count for less
  let outMs = 0, last = Date.now(), shown = -2;
  const tick = () => { const n = Date.now(); outMs += (n - last) / factor; last = n; };
  const show = () => {
    tick();
    const frac = outMs / (dur * 1000);
    const idx = frac >= 1 ? -1 : ends.findIndex((e) => frac < e);
    if (idx !== shown) { shown = idx; void setCaption(idx < 0 ? "" : parts[idx]); }
  };
  const iv = setInterval(show, 120);
  try { await actions?.(); } finally { /* keep captions running */ }
  while (outMs < (dur + PAD) * 1000) { await sleep(100); tick(); }
  clearInterval(iv);
  await setCaption("");
  timeline[timeline.length - 1].end_ms = Date.now() - t0;
  timeline[timeline.length - 1].took_s = (Date.now() - start) / 1000;
}

const cardScene = (id, card = id) => scene(id, async () => { await page.goto(`${CARDS}#${card}`); });

async function moveTo(loc, { click = false, steps = 28, pause = 350 } = {}) {
  await loc.first().scrollIntoViewIfNeeded();
  const b = await loc.first().boundingBox();
  if (!b) return;
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps });
  await sleep(pause);
  if (click) await loc.first().click();
}
const type = async (loc, text, delay = 28) => { await moveTo(loc, { click: true }); await loc.first().pressSequentially(text, { delay }); };
const idle = (s) => sleep(s * 1000);
const nav = async (name) => { await moveTo(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name }), { click: true }); await settle(); };
const shot = async (name) => {
  await page.evaluate(() => document.querySelectorAll("#__cap,#__cur").forEach((e) => (e.style.display = "none")));
  await page.screenshot({ path: join(here, `out/shots/${name}.png`) });
  await page.evaluate(() => document.querySelectorAll("#__cap,#__cur").forEach((e) => (e.style.display = "")));
};
const skips = []; // stretches spent waiting on the model; assemble.py plays them faster
async function fast(speed, action) {
  const from = Date.now() - t0;
  factor = speed;
  try { await action(); } finally { factor = 1; }
  skips.push({ from_ms: from, to_ms: Date.now() - t0, factor: speed });
}
async function settle() {
  await page.waitForFunction(() => !document.querySelector('[role="status"][aria-label="Loading"]')).catch(() => {});
  await idle(0.5);
}
async function newRequest(text) {
  await moveTo(page.getByRole("button", { name: "New request" }), { click: true });
  await type(page.getByLabel("What is needed"), text, 16);
  await idle(0.4);
  await moveTo(page.getByRole("button", { name: "Start" }), { click: true });
}
async function approveFirst(label, name) {
  const card = page.getByRole("article").filter({ hasText: label }).first();
  await card.waitFor({ timeout: 90_000 });
  await idle(0.8);
  if (name) await shot(name);
  await moveTo(card.getByRole("button", { name: "Approve", exact: true }), { click: true });
  await idle(1.2);
}

// ---- scenes ------------------------------------------------------------------------------
await cardScene("problem");
await cardScene("title");

await scene("overview", async () => {
  await page.goto(`${BASE}/app/`);
  await type(page.getByLabel("API key"), KEY, 8);
  await moveTo(page.getByRole("button", { name: "Sign in" }), { click: true });
  await page.getByRole("navigation", { name: "Main" }).waitFor();
  await settle();
  await page.mouse.move(900, 380, { steps: 30 });
  await shot("overview");
});

await scene("plan", async () => {
  await nav("Jobs");
  await newRequest(PLAN_TEXT);
  await page.getByRole("group", { name: "Plan graph" }).waitFor({ timeout: 120_000 });
});

await scene("run", async () => {
  const node = page.locator(".react-flow__node").first();
  await node.waitFor();
  await page.waitForFunction(() => document.body.innerText.includes("Done"), null, { timeout: 90_000 }).catch(() => {});
  await moveTo(node, { click: true });
  await settle();
  const found = page.getByText("What it found, and where from");
  await found.waitFor({ timeout: 20_000 }).catch(() => {});
  await found.scrollIntoViewIfNeeded().catch(() => {});
  await idle(2);
  await shot("job");
  await idle(1);
  await page.mouse.move(1250, 520, { steps: 30 });
});

await scene("rfq", async () => {
  await nav("Approvals");
  await approveFirst("Send RFQ", "approvals");
});

await scene("compare", async () => {
  await nav("Files");
  for (const f of QUOTES) {
    await moveTo(page.getByRole("button", { name: "Upload" }));
    await page.setInputFiles('input[type="file"]', f);
    await idle(1.6);
  }
  await nav("Jobs");
  await newRequest(COMPARE_TEXT);
  await page.getByRole("group", { name: "Plan graph" }).waitFor({ timeout: 120_000 });
});

await scene("bids", async () => {
  const link = page.getByRole("link", { name: "Compare bids" });
  await link.waitFor({ timeout: 120_000 });
  await page.waitForFunction(() => document.body.innerText.includes("Awaiting approval") || document.body.innerText.includes("Waiting for"), null, { timeout: 120_000 }).catch(() => {});
  await moveTo(link, { click: true });
  await page.getByRole("table", { name: "Bid comparison" }).waitFor({ timeout: 30_000 });
  await settle();
  await moveTo(page.getByText("Recommended").first());
  await idle(1.5);
  await shot("bids");
  await moveTo(page.getByText("Lines not quoted"));
  await idle(1.5);
  await moveTo(page.locator("button[aria-label*='ource'], [data-citation]").first()).catch(() => {});
});

await scene("po", async () => {
  await nav("Approvals");
  await approveFirst("Issue PO");
  await approveFirst("Issue PO");
});

await scene("forge_ask", async () => {
  await nav("Inventions");
  await moveTo(page.getByRole("button", { name: "Ask for a new skill" }), { click: true });
  await type(page.getByLabel("What should the skill do?"), FORGE_TEXT, 14);
  await moveTo(page.getByRole("button", { name: "Write it" }), { click: true });
  await fast(5, () => page.getByText("Safety scan").first().waitFor({ timeout: 150_000 }));
});

await scene("forge_review", async () => {
  await settle();
  await page.getByText(/passed/).first().scrollIntoViewIfNeeded();
  await idle(1.5);
  await shot("inventions");
  await moveTo(page.locator("summary", { hasText: "skill.py" }), { click: true });
  await idle(2.5);
  await moveTo(page.getByRole("button", { name: "Approve and activate" }), { click: true });
  await page.getByText(/^Approved/).waitFor({ timeout: 20_000 });
});

await cardScene("arch");
await cardScene("durable");
await cardScene("local");
await cardScene("integrate");
await cardScene("proof");

// ---- finish ------------------------------------------------------------------------------
const video = page.video();
const after = await browser.newContext({ viewport: { width: 1600, height: 900 } });
await after.addInitScript(() => localStorage.setItem("silp.theme", "dark"));
const p2 = await after.newPage();
await p2.goto(`${BASE}/app/`);
await p2.getByLabel("API key").fill(KEY);
await p2.getByRole("button", { name: "Sign in" }).click();
await p2.getByRole("navigation", { name: "Main" }).waitFor();
for (const [name, path] of [["costs", "costs"], ["audit", "audit"], ["jobs", "jobs"], ["files", "files"]]) {
  await p2.goto(`${BASE}/app/${path}`);
  await p2.waitForFunction(() => !document.querySelector('[role="status"][aria-label="Loading"]')).catch(() => {});
  await sleep(900);
  await p2.screenshot({ path: join(here, `out/shots/${name}.png`) });
}
await after.close();
await context.close();
await browser.close();
const raw = await video.path();
renameSync(raw, join(here, "out/raw.webm"));
writeFileSync(join(here, "out/timeline.json"), JSON.stringify({ scenes: timeline, skips, total_ms: Date.now() - t0 }, null, 1));
console.log(`recorded ${((Date.now() - t0) / 1000).toFixed(0)} s -> out/raw.webm`);
