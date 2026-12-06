import { describe, expect, it } from "vitest";
import { lowestPerLine, premiumOverCheapest } from "./bids";
import type { Bids } from "./types";

const cell = (total: number | null) => ({ landed_unit_cost: total, landed_total: total, gaps: [] });
const bids = {
  vendors: [
    { id: "a", name: "A", total_inr: 300, lead_time_days: 5, gaps: [], rank: 1, complete: true, reasons: [] },
    { id: "b", name: "B", total_inr: 330, lead_time_days: 3, gaps: [], rank: 2, complete: true, reasons: [] },
    { id: "c", name: "C", total_inr: 100, lead_time_days: 2, gaps: ["L2"], rank: null, complete: false, reasons: [] },
  ],
  rows: [
    { line_id: "L1", per_vendor: { a: cell(100), b: cell(90), c: cell(80) } },
    { line_id: "L2", per_vendor: { a: cell(200), b: cell(240), c: cell(null) } },
    { line_id: "L3", per_vendor: { a: cell(null), b: cell(null), c: cell(null) } },
  ],
} as unknown as Bids;

describe("bid helpers", () => {
  it("finds the cheapest quote per line and skips lines nobody quoted", () => {
    expect([...lowestPerLine(bids)]).toEqual([["L1", "c"], ["L2", "a"]]);
  });
  it("measures the premium against the cheapest complete bid, ignoring incomplete ones", () => {
    expect(premiumOverCheapest(bids, "a")).toBe(0);
    expect(premiumOverCheapest(bids, "b")).toBeCloseTo(0.1);
    expect(premiumOverCheapest(bids, "zzz")).toBeNull();
  });
});
