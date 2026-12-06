// Fails when a raw colour, a pixel size or an arbitrary Tailwind value appears outside the tokens.
// Colours live in src/design/tokens.css. Everything else uses the names mapped in theme.css.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const ROOT = new URL("../src", import.meta.url).pathname;
const ALLOWED = new Set(["design/tokens.css", "design/theme.css"]);
const PATTERNS = [
  [/#[0-9a-fA-F]{3,8}\b/, "hex colour"],
  [/\b(?:rgb|rgba|hsl|hsla|oklch|oklab)\(/, "colour function"],
  [/\[(?:#|rgb|hsl)[^\]]*\]/, "arbitrary colour"],
  [/\b(?:bg|text|border|ring|fill|stroke|from|to|via)-(?:red|blue|green|yellow|orange|purple|violet|indigo|pink|rose|slate|gray|zinc|neutral|stone|amber|emerald|teal|cyan|sky|lime|fuchsia)-\d{2,3}\b/, "Tailwind palette colour"],
  [/\bstyle=\{\{[^}]*\b(?:color|background|backgroundColor|borderColor)\s*:\s*["'][^"']*["']/, "inline colour"],
  [/\b(?:w|h|p|m|px|py|pt|pb|pl|pr|mx|my|gap|top|left|right|bottom|size|min-w|min-h|max-w|max-h)-\[\d+px\]/, "arbitrary pixel size"],
  [/\b(?:shadow-(?:sm|md|lg|xl|2xl)|rounded-(?:sm|lg|xl|2xl|3xl))\b/, "off-scale shadow or radius"],
];

function* files(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) yield* files(path);
    else if (/\.(tsx?|css)$/.test(name) && !/\.test\.tsx?$/.test(name)) yield path;
  }
}

let failures = 0;
for (const file of files(ROOT)) {
  const rel = relative(ROOT, file);
  if (ALLOWED.has(rel)) continue;
  readFileSync(file, "utf8")
    .split("\n")
    .forEach((line, i) => {
      for (const [re, what] of PATTERNS) {
        if (re.test(line)) {
          console.error(`${rel}:${i + 1}: ${what}: ${line.trim()}`);
          failures += 1;
        }
      }
    });
}
if (failures) {
  console.error(`\n${failures} token violation(s). Use the names in src/design/theme.css.`);
  process.exit(1);
}
console.log("tokens: ok");
