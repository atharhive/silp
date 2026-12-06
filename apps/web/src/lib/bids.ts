import type { Bids } from "./types";

/** For each line, the vendor with the lowest landed total among those that quoted it. */
export function lowestPerLine(bids: Bids): Map<string, string> {
  const out = new Map<string, string>();
  for (const row of bids.rows) {
    let best: [string, number] | null = null;
    for (const [vendor, cell] of Object.entries(row.per_vendor)) {
      if (cell.landed_total === null) continue;
      if (!best || cell.landed_total < best[1]) best = [vendor, cell.landed_total];
    }
    if (best) out.set(row.line_id, best[0]);
  }
  return out;
}

/** How much more a vendor costs than the cheapest complete bid, as a fraction (0.04 = 4% more). */
export function premiumOverCheapest(bids: Bids, vendorId: string): number | null {
  const complete = bids.vendors.filter((v) => v.complete && v.total_inr !== null);
  const own = bids.vendors.find((v) => v.id === vendorId)?.total_inr;
  if (complete.length === 0 || own === null || own === undefined) return null;
  const cheapest = Math.min(...complete.map((v) => v.total_inr as number));
  return cheapest === 0 ? null : own / cheapest - 1;
}
