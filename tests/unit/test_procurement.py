"""Units (T-UNIT-01), bid levelling (T-BID-01..03) and lead-time risk (T-LT-01..04)."""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from silp_core.procurement.leadtime import assess
from silp_core.procurement.leveling import (
    QuoteLine,
    RfqLine,
    VendorQuote,
    Weights,
    landed_cost,
    level,
)
from silp_core.procurement.units import UnitError, canonical, convert, price_per


@pytest.mark.parametrize(
    ("qty", "a", "b"),
    [("40", "mt", "kg"), ("2.5", "quintal", "kg"), ("100", "ft", "m"), ("3", "dozen", "nos"),
     ("12", "cum", "litre"), ("250", "sqft", "sqm")],
)  # fmt: skip
def test_unit_conversion_round_trips(qty: str, a: str, b: str) -> None:  # T-UNIT-01
    there = convert(qty, a, b)
    assert convert(there, b, a) == pytest.approx(D(qty), rel=D("1e-12"))


def test_known_conversions_and_aliases() -> None:
    assert convert(1, "MT", "kg") == 1000
    assert convert(40, "Tonnes", "kg") == 40000
    assert canonical("Sq.m") == "sqm" and canonical("Nos.") == "nos" and canonical("TMT") == "mt"
    assert convert(1, "ft", "mm") == D("304.8")


def test_cement_bags_need_an_explicit_bag_weight() -> None:  # T-BID-01
    assert convert(200, "bag", "kg", bag_kg=D(50)) == 10000
    assert convert(1, "mt", "bag", bag_kg=D(50)) == 20
    with pytest.raises(UnitError, match="bag weight"):
        convert(1, "bag", "kg")


def test_mixed_dimensions_and_unknown_units_are_refused_not_guessed() -> None:
    with pytest.raises(UnitError, match="cannot convert mass"):
        convert(1, "kg", "m")
    with pytest.raises(UnitError, match="unknown unit"):
        convert(1, "furlong", "m")


def test_price_per_converts_the_denominator() -> None:
    assert price_per(D(58400), "mt", "kg") == D("58.4")
    assert price_per(D(380), "bag", "kg", bag_kg=D(50)) == D("7.6")


TMT = RfqLine("L1", D(40), "mt")
CEMENT = RfqLine("L2", D(200), "bag", bag_kg=D(50))


def ql(
    line: str, price: str, unit: str, gst: str = "18", freight: str = "0", lead: int = 5
) -> QuoteLine:
    return QuoteLine(line, D(price), unit, D(gst), D(freight), lead)


def test_landed_cost_is_price_times_quantity_plus_gst_plus_freight() -> None:  # T-BID-01
    cost = landed_cost(TMT, ql("L1", "58400", "mt", "18", "12000"))
    assert cost.landed_total == D("2336000") * D("1.18") + D(12000)  # 2,768,480.00
    assert cost.landed_unit_cost == D("69212.00")
    assert "GST 18%" in cost.formula


def test_landed_cost_across_units_gives_the_same_answer() -> None:  # T-BID-01
    per_mt = landed_cost(TMT, ql("L1", "58400", "mt"))
    per_kg = landed_cost(TMT, ql("L1", "58.4", "kg"))
    assert per_mt.landed_total == per_kg.landed_total
    per_bag = landed_cost(CEMENT, ql("L2", "380", "bag", "28"))
    per_kg_cement = landed_cost(CEMENT, ql("L2", "7.6", "kg", "28"))
    assert per_bag.landed_total == per_kg_cement.landed_total == D("97280.00")


def quotes() -> list[VendorQuote]:
    return [
        VendorQuote("A", (ql("L1", "58000", "mt", lead=10), ql("L2", "380", "bag", "28", lead=3))),
        VendorQuote("B", (ql("L1", "57000", "mt", lead=7),)),  # cheap, but no cement
        VendorQuote("C", (ql("L1", "59000", "mt", lead=4), ql("L2", "385", "bag", "28", lead=2))),
    ]


def test_a_missing_line_is_a_gap_not_zero_cost() -> None:  # T-BID-02
    cmp = level([TMT, CEMENT], quotes())
    assert cmp.rows["L2"]["B"] is None
    assert cmp.gaps["B"] == ["L2"]
    ranking = {r.vendor_id: r for r in cmp.ranking}
    assert not ranking["B"].complete and "L2" in ranking["B"].reasons[0]
    # B has the lowest total only because it left cement out; it must not win.
    assert cmp.totals["B"] < cmp.totals["A"]
    assert cmp.ranking[0].vendor_id != "B" and cmp.ranking[-1].vendor_id == "B"


def test_ranking_uses_the_configured_weights_and_explains_itself() -> None:  # T-BID-03
    price_first = level([TMT, CEMENT], quotes(), Weights(1.0, 0.0, 0.0))
    speed_first = level([TMT, CEMENT], quotes(), Weights(0.0, 1.0, 0.0))
    assert price_first.ranking[0].vendor_id == "A"  # cheaper total than C
    assert speed_first.ranking[0].vendor_id == "C"  # 4 days beats 10
    assert all(len(r.reasons) >= 3 for r in price_first.ranking)


def test_ranking_is_stable_and_ties_go_to_the_shorter_lead_time() -> None:  # T-BID-03
    same = [
        VendorQuote("Z", (ql("L1", "58000", "mt", lead=9),)),
        VendorQuote("Y", (ql("L1", "58000", "mt", lead=3),)),
    ]
    w = Weights(1.0, 0.0, 0.0)  # price only, so the scores tie exactly
    first = level([TMT], same, w)
    again = level([TMT], list(reversed(same)), w)
    assert (
        [r.vendor_id for r in first.ranking] == ["Y", "Z"] == [r.vendor_id for r in again.ranking]
    )


def test_a_unit_that_cannot_be_compared_is_flagged() -> None:
    bad = [VendorQuote("A", (ql("L1", "100", "m"),))]  # metres quoted for a mass line
    cmp = level([TMT], bad)
    assert cmp.gaps["A"] == ["L1"] and "not comparable" in cmp.notes[0]


TODAY = date(2026, 12, 6)


@pytest.mark.parametrize(
    ("slack", "level_"), [(10, "low"), (5, "medium"), (1, "high"), (-3, "critical")]
)
def test_lead_time_risk_levels(slack: int, level_: str) -> None:  # T-LT-01..04
    lead = 14
    required = TODAY + timedelta(days=lead + slack)
    risk = assess("L1", "A", lead, required, TODAY)
    assert (risk.slack_days, risk.level) == (slack, level_)
    assert risk.order_by_date == TODAY + timedelta(days=slack)


@pytest.mark.parametrize(
    ("slack", "level_"),
    [(7, "low"), (6, "medium"), (3, "medium"), (2, "high"), (0, "high"), (-1, "critical")],
)
def test_lead_time_level_boundaries(slack: int, level_: str) -> None:
    risk = assess("L1", "A", 10, TODAY + timedelta(days=10 + slack), TODAY)
    assert risk.level == level_


def test_critical_mitigation_names_the_delay() -> None:
    risk = assess("L1", "A", 14, TODAY + timedelta(days=11), TODAY)
    assert "3 days late" in risk.mitigation


@pytest.mark.parametrize(
    ("written", "expected"),
    [("Bags", "bag"), ("bag", "bag"), ("Nos", "nos"), ("Tonnes", "mt"), ("kgs", "kg"),
     ("cum", "cum"), ("sqm", "sqm"), ("MT.", "mt"), ("Cubic Metre", "cum")],
)  # fmt: skip
def test_units_are_recognised_as_people_write_them(written: str, expected: str) -> None:
    assert canonical(written) == expected
