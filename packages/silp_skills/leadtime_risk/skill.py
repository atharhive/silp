"""leadtime_risk: deterministic slack calculation over the parsed quotes."""

from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from silp_core.procurement.leadtime import assess
from silp_core.skills import SkillContext
from silp_schemas import Handoff, SilpEnvelope
from silp_skills.builder import EnvelopeBuilder, breakdown
from silp_skills.config import SkillsConfig
from silp_skills.shapes import Quote


class LeadTimeInput(BaseModel):
    """The site date the material is needed by, and optionally which lines to check."""

    model_config = ConfigDict(extra="forbid")
    required_on_site_date: date
    line_dates: dict[str, date] = Field(default_factory=dict)  # per-line dates from the schedule
    line_ids: list[str] | None = None


class LeadTimeOutput(BaseModel):
    """One risk row per line per vendor."""

    model_config = ConfigDict(extra="forbid")
    risks: list[dict[str, Any]] = Field(default_factory=list)


class LeadTimeRiskSkill:
    """slack >= 7 days low, 3-6 medium, 0-2 high, < 0 critical."""

    name = "leadtime_risk"
    needs = ("parse_quote",)  # skills whose results it reads; the planner wires them in
    version = "1.0.0"
    description = "Check each quoted lead time against the date the material is needed on site."
    input_model = LeadTimeInput
    output_model = LeadTimeOutput
    irreversible = False
    approval_action: str | None = None
    allowed_tools: list[str] = []  # noqa: RUF012 - read-only

    def __init__(self, config: SkillsConfig | None = None) -> None:
        self._cfg = config or SkillsConfig()

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        assert isinstance(inp, LeadTimeInput)  # noqa: S101 - the executor validates input_model
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        envs = ctx.upstream_from("parse_quote")
        if not envs:
            return b.build(
                data={"risks": []},
                breakdown=breakdown(0, 1, 1, 0),
                status="needs_human",
                handoff=Handoff(
                    question="There are no parsed quotes to check lead times against.",
                    options=["Wait for quotes", "Cancel the job"],
                ),
            )
        today = ctx.clock.now().date()
        wanted = set(inp.line_ids) if inp.line_ids else None
        risks: list[dict[str, Any]] = []
        for env in envs:
            quote = Quote.model_validate(env.data["quote"])
            for item in quote.items:
                if wanted is not None and item.line_id not in wanted:
                    continue
                required = inp.line_dates.get(item.line_id, inp.required_on_site_date)
                r = assess(item.line_id, quote.vendor_id, item.lead_time_days, required, today)
                cite = b.cite(
                    "calculation",
                    f"leadtime/{r.vendor_id}/{r.line_id}",
                    f"slack = (required {required} - {r.lead_time_days} days "
                    f"= order by {r.order_by_date}) - today {today} = {r.slack_days} days",
                )
                b.claim(
                    f"$.risks[{len(risks)}].level",
                    f"{r.level} risk ({r.slack_days} days slack)",
                    [cite],
                )
                risks.append(
                    {
                        "line_id": r.line_id, "vendor_id": r.vendor_id,
                        "lead_time_days": r.lead_time_days, "slack_days": r.slack_days,
                        "level": r.level, "order_by_date": r.order_by_date.isoformat(),
                        "mitigation": r.mitigation,
                    }
                )  # fmt: skip
        covered = {r["line_id"] for r in risks}
        coverage = 1.0 if wanted is None else len(covered & wanted) / max(1, len(wanted))
        quality = sum(e.confidence for e in envs) / len(envs)
        warnings = [
            f"{r['vendor_id']} / {r['line_id']}: {r['level']} ({r['slack_days']} days slack)"
            for r in risks
            if r["level"] in ("high", "critical")
        ]
        return b.build(
            data={"risks": risks},
            breakdown=breakdown(coverage, 1.0, 1.0, quality),
            weights=self._cfg.confidence_for(self.name),
            warnings=warnings,
        )
