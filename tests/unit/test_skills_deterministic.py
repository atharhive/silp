"""bid_leveler and leadtime_risk skills end to end over upstream envelopes."""

import io
from datetime import timedelta
from pathlib import Path

import openpyxl

from silp_adapters.artifacts import LocalArtifactStore
from silp_core.procurement.leveling import Weights
from silp_core.trust import enforce_citations
from silp_skills.bid_leveler import BidLeveler, LevelerInput, LevelerOutput
from silp_skills.config import SkillsConfig
from silp_skills.leadtime_risk import LeadTimeInput, LeadTimeOutput, LeadTimeRiskSkill
from support_pipeline import bom_env, bom_item, context, quote_env, quote_item

BOM = [bom_item("L1", 40, "MT"), bom_item("L2", 200, "bag", bag_kg=50)]
A = quote_env(
    "A",
    "Sample — Acme Steel",
    [quote_item("L1", 58000, "MT", 10), quote_item("L2", 380, "bag", 3, gst_pct=28)],
)
B = quote_env("B", "Sample — Budget Bars", [quote_item("L1", 57000, "MT", 7)])  # no cement
C = quote_env(
    "C",
    "Sample — City Supply",
    [quote_item("L1", 59000, "MT", 4), quote_item("L2", 385, "bag", 2, gst_pct=28)],
)


def leveler(tmp_path: Path) -> BidLeveler:
    return BidLeveler(LocalArtifactStore(tmp_path / "art"))


async def test_leveler_trades_price_against_lead_time_and_says_so(tmp_path: Path) -> None:
    env = await leveler(tmp_path).run(context([bom_env(BOM), A, B, C]), LevelerInput())
    assert env.status == "ok"
    LevelerOutput.model_validate(env.data)  # T-SCHEMA-01
    enforce_citations(env)  # every claim resolves and has a citation  # T-CITE-01/02
    cmp = env.data["comparison"]
    # A is cheaper (2,834,880 vs 2,883,360) but C delivers in 4 days against 10, and lead time
    # carries weight 0.3, so C wins. The rationale must admit it costs more.
    assert cmp["totals"]["A"] < cmp["totals"]["C"]
    assert cmp["recommendation"]["vendor_id"] == "C"
    assert "₹48480.00 higher than Sample — Acme Steel" in cmp["recommendation"]["rationale"]
    assert cmp["recommendation"]["confidence"] == env.confidence
    assert all(c.kind == "calculation" for c in env.citations)
    assert "GST 28%" in next(c.snippet for c in env.citations if "A/L2" in c.ref)


async def test_leveler_follows_the_configured_weights(tmp_path: Path) -> None:
    cfg = SkillsConfig(leveler_weights=Weights(price=1.0, lead_time=0.0, reliability=0.0))
    skill = BidLeveler(LocalArtifactStore(tmp_path / "art"), cfg)
    env = await skill.run(context([bom_env(BOM), A, B, C]), LevelerInput())
    assert env.data["comparison"]["recommendation"]["vendor_id"] == "A"


async def test_leveler_exact_totals_and_scope_gap_for_the_vendor_who_skipped_a_line(
    tmp_path: Path,
) -> None:
    env = await leveler(tmp_path).run(context([bom_env(BOM), A, B, C]), LevelerInput())
    cmp = env.data["comparison"]
    assert cmp["totals"]["A"] == 2_834_880.0  # 2,320,000 x 1.18 + 76,000 x 1.28
    assert cmp["totals"]["C"] == 2_883_360.0  # 2,360,000 x 1.18 + 77,000 x 1.28
    gap = {"landed_unit_cost": None, "landed_total": None, "gaps": ["not quoted or not comparable"]}
    row_l2 = next(r for r in cmp["rows"] if r["line_id"] == "L2")
    assert row_l2["per_vendor"]["B"] == gap
    assert cmp["scope_gaps"]["B"] == ["L2"]
    ranking = {r["vendor_id"]: r for r in cmp["ranking"]}
    assert not ranking["B"]["complete"] and cmp["ranking"][-1]["vendor_id"] == "B"


async def test_leveler_writes_a_spreadsheet_that_shows_gaps_not_zeros(tmp_path: Path) -> None:
    store = LocalArtifactStore(tmp_path / "art")
    env = await BidLeveler(store).run(context([bom_env(BOM), A, B, C]), LevelerInput())
    art = await store.get(env.data["artifact_document_id"])
    sheet = openpyxl.load_workbook(io.BytesIO(art.data))["Comparison"]
    rows = list(sheet.iter_rows(values_only=True))
    assert rows[0][4:] == (
        "Sample — Acme Steel landed ₹/unit",
        "Sample — Budget Bars landed ₹/unit",
        "Sample — City Supply landed ₹/unit",
    )
    assert rows[2][5] == "NOT QUOTED"  # vendor B, cement


async def test_when_no_vendor_quoted_everything_a_human_decides(tmp_path: Path) -> None:
    env = await leveler(tmp_path).run(context([bom_env(BOM), B]), LevelerInput())
    assert env.status == "needs_human" and env.handoff is not None
    assert "L2" in env.handoff.question


async def test_leveler_without_upstream_data_asks_instead_of_guessing(tmp_path: Path) -> None:
    env = await leveler(tmp_path).run(context([]), LevelerInput())
    assert env.status == "needs_human" and env.handoff and env.data == {}


async def test_near_ties_are_called_out(tmp_path: Path) -> None:
    twin = quote_env(
        "D",
        "Sample — Twin Steel",
        [quote_item("L1", 58000, "MT", 10), quote_item("L2", 380, "bag", 3, gst_pct=28)],
    )
    env = await leveler(tmp_path).run(context([bom_env(BOM), A, twin]), LevelerInput())
    assert any("within 2%" in w for w in env.warnings)


async def test_leadtime_levels_and_warnings() -> None:  # T-LT-01..04 through the skill
    clock_day = context().clock.now().date()
    quotes = quote_env(
        "A",
        "Acme",
        [
            quote_item("L1", 1, "MT", 10),  # needed in 20 days -> slack 10
            quote_item("L2", 1, "MT", 15),  # slack 5
            quote_item("L3", 1, "MT", 19),  # slack 1
            quote_item("L4", 1, "MT", 23),  # slack -3
        ],
    )

    required = clock_day + timedelta(days=20)
    env = await LeadTimeRiskSkill().run(
        context([quotes]), LeadTimeInput(required_on_site_date=required)
    )
    LeadTimeOutput.model_validate(env.data)
    enforce_citations(env)
    levels = {r["line_id"]: (r["slack_days"], r["level"]) for r in env.data["risks"]}
    assert levels == {
        "L1": (10, "low"),
        "L2": (5, "medium"),
        "L3": (1, "high"),
        "L4": (-3, "critical"),
    }
    assert len(env.warnings) == 2 and "critical" in env.warnings[1]


async def test_leadtime_can_be_limited_to_some_lines_and_needs_quotes() -> None:
    quotes = quote_env("A", "Acme", [quote_item("L1", 1, "MT", 5), quote_item("L2", 1, "MT", 5)])
    required = context().clock.now().date()
    env = await LeadTimeRiskSkill().run(
        context([quotes]), LeadTimeInput(required_on_site_date=required, line_ids=["L2", "L9"])
    )
    assert [r["line_id"] for r in env.data["risks"]] == ["L2"]
    assert env.confidence_breakdown.source_coverage == 0.5  # L9 had no quote
    empty = await LeadTimeRiskSkill().run(
        context([]), LeadTimeInput(required_on_site_date=required)
    )
    assert empty.status == "needs_human"


async def test_leadtime_uses_a_line_specific_date_from_the_schedule_when_given() -> None:
    quotes = quote_env("A", "Acme", [quote_item("L1", 1, "MT", 5), quote_item("L2", 1, "MT", 5)])
    today = context().clock.now().date()
    inp = LeadTimeInput(
        required_on_site_date=today + timedelta(days=30),  # the default: plenty of time
        line_dates={"L2": today + timedelta(days=2)},  # but L2 is needed in 2 days
    )
    env = await LeadTimeRiskSkill().run(context([quotes]), inp)
    levels = {r["line_id"]: (r["slack_days"], r["level"]) for r in env.data["risks"]}
    assert levels == {"L1": (25, "low"), "L2": (-3, "critical")}
    assert "required " + str(today + timedelta(days=2)) in env.citations[1].snippet
