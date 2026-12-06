import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

/** WCAG contrast of every text/background pair the design system uses, in both themes. */
const css = readFileSync(resolve(process.cwd(), "src/design/tokens.css"), "utf8");

function block(selector: string): Record<string, string> {
  const start = css.indexOf(selector + " {");
  const body = css.slice(css.indexOf("{", start) + 1, css.indexOf("\n}", start));
  const out: Record<string, string> = {};
  for (const m of body.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})/g)) out[m[1]!] = m[2]!;
  return out;
}

const light = block(":root");
const dark = { ...light, ...block(':root[data-theme="dark"]') };

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

const PAIRS: [string, string][] = [
  ["fg", "bg"],
  ["fg", "surface"],
  ["fg-2", "bg"],
  ["fg-2", "surface"],
  ["fg-2", "surface-2"],
  ["fg-3", "bg"],
  ["fg-3", "surface"],
  ["fg-3", "surface-2"],
  ["accent-fg", "accent"],
  ["accent-fg", "accent-hover"],
  ["accent-text", "surface"],
  ["accent-text", "accent-soft"],
  ["success", "surface"],
  ["success", "success-soft"],
  ["warning", "surface"],
  ["warning", "warning-soft"],
  ["danger", "surface"],
  ["danger", "danger-soft"],
  ["info", "surface"],
  ["info", "info-soft"],
];

describe.each([
  ["light", light],
  ["dark", dark],
])("%s theme meets WCAG AA (4.5:1) for text", (_name, theme) => {
  it.each(PAIRS)("%s on %s", (fg, bg) => {
    const ratio = contrast(theme[fg]!, theme[bg]!);
    expect(ratio, `${fg} ${theme[fg]} on ${bg} ${theme[bg]} = ${ratio.toFixed(2)}`).toBeGreaterThanOrEqual(4.5);
  });
});

describe("the accent is used once", () => {
  it("has a single accent hue family", () => {
    expect(light["accent"]).toBe("#e8a33d");
    expect(dark["accent"]).toBe("#e8a33d");
  });
});
