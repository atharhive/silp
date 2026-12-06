"""Grounding: T-GROUND-01 (names) and T-GROUND-02 (numbers)."""

from decimal import Decimal

from silp_core.trust import (
    GroundingReport,
    check_names,
    check_numbers,
    extract_numbers,
    filter_grounded,
    name_in_sources,
    number_in_sources,
)

SOURCE = "Quote from Apex Metals Pune. TMT Fe500D rate: ₹58,400/MT ex-works. Total ₹5,00,000."


def test_vendor_absent_from_sources_is_stripped_and_flagged() -> None:  # T-GROUND-01
    vendors = [{"name": "Apex Metals"}, {"name": "Zenith Steels Pvt Ltd"}]
    kept, report = filter_grounded(vendors, lambda v: v["name"], [SOURCE])
    assert kept == [{"name": "Apex Metals"}]
    assert report.ungrounded == ("Zenith Steels Pvt Ltd",)
    assert report.score == 0.5


def test_name_match_tolerates_small_typos_and_case() -> None:
    assert name_in_sources("APEX METAL", [SOURCE])
    assert not name_in_sources("Apex Cement", [SOURCE])


def test_empty_name_is_never_grounded() -> None:
    assert not name_in_sources("  ", [SOURCE])


def test_price_within_half_percent_is_grounded_otherwise_flagged() -> None:  # T-GROUND-02
    assert number_in_sources(58400, [SOURCE])
    assert number_in_sources(58450, [SOURCE])  # +0.086%
    assert not number_in_sources(59000, [SOURCE])  # +1.03%
    report = check_numbers([58400, 59000], [SOURCE])
    assert report.grounded == ("58400",)
    assert report.ungrounded == ("59000",)


def test_extract_numbers_reads_indian_and_western_grouping() -> None:
    assert extract_numbers("₹5,00,000 and 500,000 and 12.5") == [
        Decimal("500000"),
        Decimal("500000"),
        Decimal("12.5"),
    ]


def test_check_names_reports_both_sides() -> None:
    report = check_names(["Apex Metals", "Nobody Ltd"], [SOURCE])
    assert report.grounded == ("Apex Metals",)
    assert report.ungrounded == ("Nobody Ltd",)


def test_empty_report_scores_one() -> None:
    assert GroundingReport((), ()).score == 1.0
