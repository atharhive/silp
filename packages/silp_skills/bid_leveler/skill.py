"""bid_leveler: reads the BOM and parsed quotes from upstream tasks and ranks vendors.

All money maths is deterministic Python (silp_core.procurement). No model is called.
"""

import io
from decimal import Decimal
from typing import Any

import openpyxl
from pydantic import BaseModel, ConfigDict, Field

from silp_core.procurement.leveling import (
    Comparison,
    QuoteLine,
    RfqLine,
    VendorQuote,
    level,
)
from silp_core.skills import SkillContext
from silp_core.skills.ports import ArtifactPort
from silp_schemas import Handoff, SilpEnvelope
from silp_skills.builder import EnvelopeBuilder, breakdown
from silp_skills.config import SkillsConfig
from silp_skills.shapes import BomItem, Quote

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class LevelerInput(BaseModel):
    """Optional vendor reliability scores (0..1); unknown vendors score a neutral 0.5."""

    model_config = ConfigDict(extra="forbid")
    reliability: dict[str, float] = Field(default_factory=dict)


class LevelerOutput(BaseModel):
    """The comparison, as in PRD 8.4, plus the generated spreadsheet's document id."""

    model_config = ConfigDict(extra="forbid")
    comparison: dict[str, Any]
    artifact_document_id: str


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


class BidLeveler:
    """Compares vendors line by line on landed cost and recommends one."""

    name = "bid_leveler"
    needs = ("parse_quote",)  # skills whose results it reads; the planner wires them in
    version = "1.0.0"
    description = (
        "Compare vendor quotes on landed cost (GST and freight included) and recommend one."
    )
    input_model = LevelerInput
    output_model = LevelerOutput
    irreversible = False
    approval_action: str | None = None
    allowed_tools: list[str] = []  # noqa: RUF012 - read-only

    def __init__(self, artifacts: ArtifactPort, config: SkillsConfig | None = None) -> None:
        self._artifacts = artifacts
        self._cfg = config or SkillsConfig()

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        assert isinstance(inp, LevelerInput)  # noqa: S101 - the executor validates input_model
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        boms, quote_envs = ctx.upstream_from("bom_extractor"), ctx.upstream_from("parse_quote")
        if not boms or not quote_envs:
            return b.build(
                data={},
                breakdown=breakdown(0, 0, 0, 0),
                status="needs_human",
                handoff=Handoff(
                    question="There is nothing to compare yet: the plan has no parsed quotes "
                    "or no bill of materials ahead of this step. How should I proceed?",
                    options=["Wait for quotes", "Add the missing step", "Cancel the job"],
                ),
            )
        items = [BomItem.model_validate(i) for env in boms for i in env.data["items"]]
        quotes = [Quote.model_validate(env.data["quote"]) for env in quote_envs]
        names = {q.vendor_id: q.vendor_name for q in quotes}
        lines = [
            RfqLine(i.line_id, _dec(i.quantity), i.unit, _dec(i.bag_kg) if i.bag_kg else None)
            for i in items
        ]
        vendor_quotes = [
            VendorQuote(
                q.vendor_id,
                tuple(
                    QuoteLine(
                        qi.line_id,
                        _dec(qi.unit_price),
                        qi.unit,
                        _dec(qi.gst_pct),
                        _dec(qi.freight),
                        qi.lead_time_days,
                    )
                    for qi in q.items
                ),
                inp.reliability.get(q.vendor_id, 0.5),
            )
            for q in quotes
        ]
        cmp = level(lines, vendor_quotes, self._cfg.leveler_weights)
        data = self._data(items, cmp, names)
        doc_id = await self._artifacts.put("bid-comparison.xlsx", _xlsx(items, cmp, names), XLSX)

        winner = next((r for r in cmp.ranking if r.complete), None)
        cites: dict[tuple[str, str], str] = {}
        for line_id, per_vendor in cmp.rows.items():
            for vendor_id, cost in per_vendor.items():
                if cost:
                    cites[(vendor_id, line_id)] = b.cite(
                        "calculation", f"landed_cost/{vendor_id}/{line_id}", cost.formula
                    )
        warnings = list(cmp.notes)
        if winner is None:
            return self._no_complete_bid(b, data, doc_id, cmp, names, warnings)
        recommendation = self._recommend(cmp, names)
        data["recommendation"] = recommendation
        winner_cites = [c for (v, _), c in cites.items() if v == winner.vendor_id]
        b.claim(
            "$.comparison.recommendation.vendor_id",
            f"{names[winner.vendor_id]} ranks first on landed cost, lead time and reliability",
            winner_cites,
        )
        b.claim(
            f"$.comparison.totals.{winner.vendor_id}",
            f"Landed total for {names[winner.vendor_id]} is ₹{cmp.totals[winner.vendor_id]}",
            winner_cites,
        )
        data = {"comparison": data, "artifact_document_id": doc_id}
        quoted = sum(1 for r in cmp.rows.values() for c in r.values() if c)
        possible = max(1, len(lines) * len(quotes))
        parse_quality = sum(e.confidence for e in quote_envs) / len(quote_envs)
        env = b.build(
            data=data,
            breakdown=breakdown(quoted / possible, 1.0, 1.0, parse_quality),
            weights=self._cfg.confidence_for(self.name),
            warnings=warnings + _tie_warning(cmp, names, self._cfg.near_tie_margin),
        )
        recommendation["confidence"] = env.confidence
        return env.model_copy(update={"data": data})

    def _no_complete_bid(
        self,
        b: EnvelopeBuilder,
        data: dict[str, Any],
        doc_id: str,
        cmp: Comparison,
        names: dict[str, str],
        warnings: list[str],
    ) -> SilpEnvelope:
        missing = {names[v]: ids for v, ids in cmp.gaps.items() if ids}
        detail = "; ".join(f"{n}: {', '.join(ids)}" for n, ids in missing.items())
        return b.build(
            data={"comparison": data, "artifact_document_id": doc_id},
            breakdown=breakdown(0.5, 1.0, 1.0, 0.5),
            status="needs_human",
            handoff=Handoff(
                question=f"No vendor quoted every line. Missing lines: {detail}. How to proceed?",
                options=["Ask vendors to complete their quotes", "Split the order", "Cancel"],
            ),
            warnings=warnings,
        )

    @staticmethod
    def _data(items: list[BomItem], cmp: Comparison, names: dict[str, str]) -> dict[str, Any]:
        rows = []
        for item in items:
            per_vendor = {}
            for vendor_id in names:
                cost = cmp.rows[item.line_id].get(vendor_id)
                per_vendor[vendor_id] = {
                    "landed_unit_cost": float(cost.landed_unit_cost) if cost else None,
                    "landed_total": float(cost.landed_total) if cost else None,
                    "gaps": [] if cost else ["not quoted or not comparable"],
                }
            rows.append({"line_id": item.line_id, "per_vendor": per_vendor})
        return {
            "basis": "landed unit cost in the BOM unit, GST and freight included",
            "rows": rows,
            "totals": {v: float(t) for v, t in cmp.totals.items()},
            "scope_gaps": cmp.gaps,
            "ranking": [
                {"vendor_id": r.vendor_id, "score": r.score, "complete": r.complete,
                 "reasons": list(r.reasons)}
                for r in cmp.ranking
            ],
        }  # fmt: skip

    @staticmethod
    def _recommend(cmp: Comparison, names: dict[str, str]) -> dict[str, Any]:
        winner, *rest = (r for r in cmp.ranking if r.complete)
        rationale = f"{names[winner.vendor_id]}: " + "; ".join(winner.reasons)
        if rest:
            saving = cmp.totals[rest[0].vendor_id] - cmp.totals[winner.vendor_id]
            word = "lower" if saving >= 0 else "higher"
            rationale += f". Landed total is ₹{abs(saving)} {word} than {names[rest[0].vendor_id]}."
        return {"vendor_id": winner.vendor_id, "rationale": rationale, "confidence": 0.0}


def _tie_warning(cmp: Comparison, names: dict[str, str], margin: float) -> list[str]:
    complete = [r for r in cmp.ranking if r.complete]
    if len(complete) >= 2 and complete[0].score - complete[1].score <= margin:
        a, c = names[complete[0].vendor_id], names[complete[1].vendor_id]
        return [f"{a} and {c} are within {margin:.0%} on score; review before deciding"]
    return []


def _xlsx(items: list[BomItem], cmp: Comparison, names: dict[str, str]) -> bytes:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None  # noqa: S101
    sheet.title = "Comparison"
    vendors = list(names)
    sheet.append(
        ["Line", "Description", "Qty", "Unit", *[f"{names[v]} landed ₹/unit" for v in vendors]]
    )
    for item in items:
        costs = [cmp.rows[item.line_id].get(v) for v in vendors]
        sheet.append(
            [item.line_id, item.description, item.quantity, item.unit]
            + [float(c.landed_unit_cost) if c else "NOT QUOTED" for c in costs]
        )
    totals = book.create_sheet("Totals")
    totals.append(["Vendor", "Landed total ₹ (quoted lines)", "Complete", "Score"])
    ranks = {r.vendor_id: r for r in cmp.ranking}
    for r in cmp.ranking:
        totals.append(
            [
                names[r.vendor_id],
                float(cmp.totals[r.vendor_id]),
                r.complete,
                ranks[r.vendor_id].score,
            ]
        )
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
