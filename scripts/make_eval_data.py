"""Generate the eval sets in data/eval/{dev,heldout}. Run: python scripts/make_eval_data.py

Every expected value is worked out here by plain arithmetic from the rules in the PRD, with its
own small implementation, not by calling the skills under test. The two sets use different seeds
and different vendor and item names, and the held-out set is never used while tuning.
Everything is fictional (see data/SOURCES.md).
"""

import csv
import json
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "data/eval"
ITEMS = {
    "dev": [("TMT bars", "Fe500D 12mm", "MT", 20, 60), ("OPC 53 grade cement", "IS 269", "Bags", 100, 900),
            ("River sand", "zone II", "cum", 20, 120), ("Binding wire", "18 gauge", "kg", 100, 900),
            ("20mm aggregate", "crushed", "cum", 20, 150), ("Red bricks", "class 75", "nos", 1000, 9000),
            ("PVC conduit", "25mm", "m", 100, 900), ("Plywood", "18mm BWP", "nos", 20, 200)],
    "heldout": [("Fly ash bricks", "230x110x75", "nos", 2000, 12000), ("PPC cement", "IS 1489", "Bags", 150, 1200),
                ("Steel plates", "10mm MS", "kg", 200, 2500), ("M-sand", "washed", "cum", 15, 90),
                ("Waterproofing", "PU coat", "ltr", 50, 400), ("CPVC pipe", "20mm", "m", 100, 700),
                ("Door frames", "teak 4x2", "nos", 5, 60), ("Paint primer", "acrylic", "ltr", 20, 300)],
}  # fmt: skip
VENDORS = {"dev": ["Alpha Traders", "Beta Supply", "Gamma Metals", "Delta Build"],
           "heldout": ["Orion Materials", "Pioneer Depot", "Sagar Steels", "Tara Suppliers"]}  # fmt: skip
PAISE = Decimal("0.01")


def money(x: Decimal) -> float:
    return float(x.quantize(PAISE, rounding=ROUND_HALF_UP))


def level(slack: int) -> str:
    return "low" if slack >= 7 else "medium" if slack >= 3 else "high" if slack >= 0 else "critical"


def bom_case(rng: random.Random, n: int, split: str, out: Path) -> None:
    pool = ITEMS[split]
    chosen = rng.sample(pool, rng.randint(3, 7))
    rows, expected = [], []
    for i, (desc, spec, unit, lo, hi) in enumerate(chosen, 1):
        qty = rng.randint(lo, hi)
        shown = f"{qty:,}" if qty >= 1000 and rng.random() < 0.5 else str(qty)  # "1,200" sometimes
        rows.append([str(i), desc, spec, shown, unit])
        expected.append({"description": desc, "quantity": qty, "unit": unit})
    if n % 3 == 0:
        rows.insert(2, ["", "", "", "", ""])  # a blank row
    rows.append(["", "Total", "", "", ""])  # a footer that is not an item
    with (out / f"{n:02d}.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["S.No", "Item Description", "Specification", "Qty", "Unit"])
        w.writerows(rows)
    (out / f"{n:02d}.expected.json").write_text(json.dumps({"items": expected}, indent=1))


def bid_case(rng: random.Random, n: int, split: str, out: Path) -> None:
    picked = rng.sample(ITEMS[split], rng.randint(2, 5))
    lines = [(f"L{i + 1}", d, u, rng.randint(lo, hi)) for i, (d, _, u, lo, hi) in enumerate(picked)]
    names = rng.sample(VENDORS[split], rng.randint(2, 4))
    with_gaps = n % 3 == 0  # one case in three has vendors that skip lines (vendor 1 never does)
    best = rng.randrange(len(names))
    base = {lid: Decimal(rng.randint(50, 900)) for lid, *_ in lines}
    gst = {lid: rng.choice([5, 12, 18, 28]) for lid, *_ in lines}
    quotes, totals, gaps = [], {}, {}
    for vi, name in enumerate(names):
        vid, items, total, missing = f"v{vi + 1}", [], Decimal(0), []
        for lid, _, unit, qty in lines:
            if with_gaps and vi != 0 and rng.random() < 0.3:
                missing.append(lid)
                continue
            is_best = vi == best and not with_gaps
            price = (
                base[lid] * (Decimal("0.80") if is_best else Decimal(1 + rng.randint(5, 30) / 100))
            ).quantize(PAISE)
            freight = rng.randint(0, 1500)
            lead = rng.randint(1, 2) if is_best else rng.randint(3, 20)
            items.append(
                {
                    "line_id": lid,
                    "unit_price": float(price),
                    "unit": unit,
                    "gst_pct": gst[lid],
                    "freight": freight,
                    "lead_time_days": lead,
                }
            )
            total += price * qty * (1 + Decimal(gst[lid]) / 100) + freight
        quotes.append({"vendor_id": vid, "vendor_name": name, "items": items})
        gaps[vid] = missing
        if not missing:
            totals[vid] = money(total)
    # An unambiguous winner exists only where one vendor is cheapest AND fastest on every line.
    top = (
        f"v{best + 1}" if not with_gaps and min(totals, key=totals.get) == f"v{best + 1}" else None
    )
    case = {"lines": [{"line_id": a, "description": b, "unit": c, "quantity": d} for a, b, c, d in lines],
            "quotes": quotes, "expected": {"totals": totals, "gaps": gaps, "top1": top}}  # fmt: skip
    (out / f"{n:02d}.json").write_text(json.dumps(case, indent=1))


def risk_case(rng: random.Random, n: int, out: Path) -> None:
    today = date(2026, 12, 6)
    rows = []
    for i in range(rng.randint(4, 8)):
        lead = rng.randint(1, 30)
        slack = rng.randint(-5, 20)
        required = today + timedelta(days=lead + slack)
        rows.append(
            {
                "line_id": f"L{i + 1}",
                "lead_time_days": lead,
                "required": required.isoformat(),
                "expected_level": level(slack),
                "expected_slack": slack,
            }
        )
    (out / f"{n:02d}.json").write_text(
        json.dumps({"today": today.isoformat(), "rows": rows}, indent=1)
    )


def main() -> None:
    for split, seed in (("dev", 20261206), ("heldout", 20270115)):
        rng = random.Random(seed)
        for kind in ("bom", "bids", "leadtime"):
            (ROOT / split / kind).mkdir(parents=True, exist_ok=True)
        for n in range(1, 16):
            bom_case(rng, n, split, ROOT / split / "bom")
            bid_case(rng, n, split, ROOT / split / "bids")
            risk_case(rng, n, ROOT / split / "leadtime")


if __name__ == "__main__":
    main()
