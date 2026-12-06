"""Bid levelling (PRD 8.4): landed cost on a common basis, scope gaps, ranking.

All money is Decimal. A line a vendor did not quote is a gap, never zero cost (T-BID-02).
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from silp_core.procurement.units import UnitError, price_per

PAISE = Decimal("0.01")


def plain(value: Decimal) -> str:
    """A number without exponent or trailing zeros (28.0 -> 28, 0.50 -> 0.5)."""
    return format(value.normalize(), "f")


def money(value: Decimal) -> Decimal:
    """Round to paise."""
    return value.quantize(PAISE, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class RfqLine:
    """A line the project wants to buy, in the project's unit."""

    line_id: str
    quantity: Decimal
    unit: str
    bag_kg: Decimal | None = None  # needed only when bags are involved


@dataclass(frozen=True)
class QuoteLine:
    """What a vendor quoted for one line, in the vendor's unit."""

    line_id: str
    unit_price: Decimal
    unit: str
    gst_pct: Decimal
    freight: Decimal  # total freight for this line, in INR
    lead_time_days: int


@dataclass(frozen=True)
class VendorQuote:
    """One vendor's quote."""

    vendor_id: str
    lines: tuple[QuoteLine, ...]
    reliability: float = 0.5  # 0..1, from past performance; neutral when unknown


@dataclass(frozen=True)
class Weights:
    """Scoring weights (PRD defaults: price 0.5, lead time 0.3, reliability 0.2)."""

    price: float = 0.5
    lead_time: float = 0.3
    reliability: float = 0.2


@dataclass(frozen=True)
class LineCost:
    """Landed cost for one line from one vendor."""

    landed_unit_cost: Decimal  # per project unit, GST and freight included
    landed_total: Decimal
    formula: str  # shown as a calculation citation


@dataclass(frozen=True)
class Ranked:
    """A vendor's position."""

    vendor_id: str
    score: float
    complete: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Comparison:
    """Result of levelling quotes against an RFQ."""

    rows: dict[str, dict[str, LineCost | None]]  # line_id -> vendor_id -> cost (None = gap)
    gaps: dict[str, list[str]]  # vendor_id -> line_ids not quoted or not comparable
    totals: dict[str, Decimal]  # vendor_id -> landed total over quoted lines
    max_lead_days: dict[str, int]
    ranking: list[Ranked]
    notes: list[str] = field(default_factory=list)


def landed_cost(line: RfqLine, quote: QuoteLine) -> LineCost:
    """landed = unit price (converted to the project unit) x qty, + GST, + freight."""
    per_unit = price_per(quote.unit_price, quote.unit, line.unit, bag_kg=line.bag_kg)
    base = per_unit * line.quantity
    gst = base * quote.gst_pct / Decimal(100)
    total = base + gst + quote.freight
    formula = (
        f"landed_total = ({plain(quote.unit_price)} per {quote.unit} -> {plain(money(per_unit))} "
        f"per {line.unit}) x {plain(line.quantity)} + GST {plain(quote.gst_pct)}% "
        f"+ freight {plain(quote.freight)}"
    )
    return LineCost(money(total / line.quantity), money(total), formula)


def level(
    lines: list[RfqLine], quotes: list[VendorQuote], weights: Weights | None = None
) -> Comparison:
    """Compare vendors line by line, then rank them."""
    w = weights or Weights()
    rows: dict[str, dict[str, LineCost | None]] = {ln.line_id: {} for ln in lines}
    gaps: dict[str, list[str]] = {q.vendor_id: [] for q in quotes}
    totals = {q.vendor_id: Decimal(0) for q in quotes}
    lead = {q.vendor_id: 0 for q in quotes}
    notes: list[str] = []
    for q in quotes:
        by_line = {ql.line_id: ql for ql in q.lines}
        for ln in lines:
            ql = by_line.get(ln.line_id)
            if ql is None:
                rows[ln.line_id][q.vendor_id] = None
                gaps[q.vendor_id].append(ln.line_id)
                continue
            try:
                cost = landed_cost(ln, ql)
            except UnitError as exc:
                rows[ln.line_id][q.vendor_id] = None
                gaps[q.vendor_id].append(ln.line_id)
                notes.append(f"{q.vendor_id} / {ln.line_id}: not comparable ({exc})")
                continue
            rows[ln.line_id][q.vendor_id] = cost
            totals[q.vendor_id] += cost.landed_total
            lead[q.vendor_id] = max(lead[q.vendor_id], ql.lead_time_days)
    ranking = _rank(quotes, totals, lead, gaps, w)
    return Comparison(rows, gaps, {k: money(v) for k, v in totals.items()}, lead, ranking, notes)


def _rank(
    quotes: list[VendorQuote],
    totals: dict[str, Decimal],
    lead: dict[str, int],
    gaps: dict[str, list[str]],
    w: Weights,
) -> list[Ranked]:
    complete = [q.vendor_id for q in quotes if not gaps[q.vendor_id]]
    # Price and lead time are normalised against complete vendors only, so a vendor cannot
    # look cheap by leaving lines out.
    pool = complete or [q.vendor_id for q in quotes]
    lowest = min((totals[v] for v in pool if totals[v] > 0), default=Decimal(0))
    fastest = min((lead[v] for v in pool if lead[v] > 0), default=0)
    ranked: list[Ranked] = []
    for q in quotes:
        v = q.vendor_id
        price_score = float(lowest / totals[v]) if totals[v] > 0 and lowest > 0 else 0.0
        lead_score = fastest / lead[v] if lead[v] > 0 and fastest > 0 else 1.0
        score = w.price * price_score + w.lead_time * lead_score + w.reliability * q.reliability
        reasons = [
            f"landed total ₹{money(totals[v])} ({price_score:.0%} of best price score)",
            f"longest lead time {lead[v]} days",
            f"reliability {q.reliability:.0%}",
        ]
        if gaps[v]:
            reasons.insert(0, f"did not quote or not comparable: {', '.join(sorted(gaps[v]))}")
        ranked.append(Ranked(v, round(score, 4), not gaps[v], tuple(reasons)))
    # Complete bids always outrank incomplete ones; ties go to the shorter lead time, then id.
    ranked.sort(key=lambda r: (not r.complete, -r.score, lead[r.vendor_id], r.vendor_id))
    return ranked
