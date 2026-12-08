"""Purchase-order skills. Amounts come from the levelled comparison, never from model text."""

from collections.abc import Mapping
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from silp_core.procurement.leveling import money
from silp_core.skills import Mail, SkillContext
from silp_core.skills.ports import VendorHistory
from silp_schemas import Handoff, SilpEnvelope
from silp_skills.builder import EnvelopeBuilder, breakdown
from silp_skills.config import SkillsConfig
from silp_skills.shapes import BomItem

_NO_TOOLS: list[str] = []


def _ask(b: EnvelopeBuilder, question: str, options: list[str]) -> SilpEnvelope:
    return b.build(
        data={}, breakdown=breakdown(0, 1, 1, 0), status="needs_human",
        handoff=Handoff(question=question, options=options),
    )  # fmt: skip


# ---- draft_po ---------------------------------------------------------------------------


class DraftPoInput(BaseModel):
    """Delivery and payment terms. The vendor and amount are never chosen here."""

    model_config = ConfigDict(extra="forbid")
    delivery_address: str = Field(min_length=1)
    payment_terms: str = "30 days from delivery"


class DraftPoOutput(BaseModel):
    """A purchase order ready for approval."""

    model_config = ConfigDict(extra="forbid")
    po_number: str
    vendor: dict[str, Any]
    lines: list[dict[str, Any]]
    amount_inr: float
    delivery_address: str
    payment_terms: str
    expected_delivery_date: str
    first_time_vendor: bool


class DraftPo:
    """Turns the levelled recommendation into a PO draft."""

    name = "draft_po"
    needs = (
        "bid_leveler",
        "bom_extractor",
        "parse_quote",
    )  # skills whose results it reads; the planner wires them in
    version = "1.0.0"
    description = "Draft a purchase order for the recommended vendor from the levelled comparison."
    input_model = DraftPoInput
    output_model = DraftPoOutput
    irreversible = False
    approval_action: str | None = None
    allowed_tools = _NO_TOOLS

    def __init__(self, history: VendorHistory, config: SkillsConfig | None = None) -> None:
        self._history, self._cfg = history, config or SkillsConfig()

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        assert isinstance(inp, DraftPoInput)  # noqa: S101 - validated by the executor
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        levels, boms = ctx.upstream_from("bid_leveler"), ctx.upstream_from("bom_extractor")
        quotes = {
            e.data["quote"]["vendor_id"]: e.data["quote"] for e in ctx.upstream_from("parse_quote")
        }
        if not levels or not boms or "recommendation" not in levels[0].data.get("comparison", {}):
            return _ask(
                b,
                "There is no recommended vendor to raise a purchase order for yet.",
                ["Wait for the comparison", "Cancel the job"],
            )
        cmp = levels[0].data["comparison"]
        vendor_id = cmp["recommendation"]["vendor_id"]
        quote = quotes.get(vendor_id, {})
        items = {i["line_id"]: BomItem.model_validate(i) for e in boms for i in e.data["items"]}
        lines: list[dict[str, Any]] = []
        for row in cmp["rows"]:
            cost = row["per_vendor"][vendor_id]
            if cost["landed_total"] is None:  # the recommended vendor is always complete
                return _ask(
                    b, f"{vendor_id} has no price for {row['line_id']}.", ["Cancel the job"]
                )
            item = items[row["line_id"]]
            lines.append({"line_id": item.line_id, "description": item.description,
                          "quantity": item.quantity, "unit": item.unit,
                          "landed_unit_cost": cost["landed_unit_cost"],
                          "line_total": cost["landed_total"]})  # fmt: skip
        amount = money(sum((Decimal(str(line["line_total"])) for line in lines), Decimal(0)))
        lead = max((i["lead_time_days"] for i in quote.get("items", [])), default=0)
        first_time = not await self._history.has_history(vendor_id)
        data = {
            "po_number": f"PO-{ctx.task_id[-8:]}",
            "vendor": {"vendor_id": vendor_id, "name": quote.get("vendor_name", vendor_id)},
            "lines": lines, "amount_inr": float(amount),
            "delivery_address": inp.delivery_address, "payment_terms": inp.payment_terms,
            "expected_delivery_date": (ctx.clock.now().date() + timedelta(days=lead)).isoformat(),
            "first_time_vendor": first_time,
        }  # fmt: skip
        total_cite = b.cite(
            "event", f"bid_leveler/{vendor_id}/total", f"landed total for {vendor_id}: {amount}"
        )
        b.claim("$.amount_inr", f"PO value is ₹{amount} (the levelled landed total)", [total_cite])
        b.claim("$.vendor.vendor_id", f"{vendor_id} is the recommended vendor", [total_cite])
        warnings = ["first PO to this vendor: a project manager must approve"] if first_time else []
        return b.build(
            data=data, breakdown=breakdown(1, 1, 1, levels[0].confidence),
            weights=self._cfg.confidence_for(self.name), warnings=warnings,
        )  # fmt: skip


# ---- issue_po ---------------------------------------------------------------------------


class IssuePoInput(BaseModel):
    """No choices: the approved draft is what is issued."""

    model_config = ConfigDict(extra="forbid")


class IssuePoOutput(BaseModel):
    """The issued PO."""

    model_config = ConfigDict(extra="forbid")
    po_number: str
    status: Literal["issued"]
    amount_inr: float
    vendor_id: str
    expected_delivery_date: str
    emailed: bool


class IssuePo:
    """Emails the PO to the vendor. Needs approval; amount and vendor status come from the draft."""

    name = "issue_po"
    needs = ("draft_po",)  # skills whose results it reads; the planner wires them in
    version = "1.0.0"
    description = "Issue the approved purchase order to the vendor."
    input_model = IssuePoInput
    output_model = IssuePoOutput
    irreversible = True
    approval_action: str | None = "issue_po"
    allowed_tools = ["mail"]  # noqa: RUF012 - fixed

    def __init__(self, vendor_emails: Mapping[str, str] | None = None) -> None:
        self._emails = dict(vendor_emails or {})

    def approval_context(self, upstream: Mapping[str, SilpEnvelope]) -> dict[str, Any]:
        """The policy sees the draft's verified amount, not anything a planner wrote."""
        drafts = [e for e in upstream.values() if e.skill == "draft_po"]
        if not drafts:  # no verified amount: ask for the strictest approval
            return {"amount_inr": 10**12, "first_time_vendor": True}
        d = drafts[0].data
        return {"amount_inr": d["amount_inr"], "first_time_vendor": d["first_time_vendor"]}

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        drafts = ctx.upstream_from("draft_po")
        if not drafts:
            return _ask(b, "There is no drafted purchase order to issue.", ["Cancel the job"])
        po = drafts[0].data
        vendor_id = po["vendor"]["vendor_id"]
        to = self._emails.get(vendor_id)
        emailed = False
        if to:
            lines = "\n".join(
                f"{ln['line_id']}. {ln['description']}: {ln['quantity']} {ln['unit']} "
                f"@ ₹{ln['landed_unit_cost']}" for ln in po["lines"]
            )  # fmt: skip
            body = (
                f"Purchase order {po['po_number']} for ₹{po['amount_inr']}.\n\n{lines}\n\n"
                f"Deliver to: {po['delivery_address']}\nPayment: {po['payment_terms']}\n"
            )
            emailed = await ctx.mail.send(
                Mail(to, f"Purchase order {po['po_number']}", body),
                f"{ctx.idempotency_key}:{vendor_id}",
            )
        cite = b.cite(
            "event", f"draft_po/{po['po_number']}", f"{po['po_number']} for ₹{po['amount_inr']}"
        )
        b.claim("$.status", f"{po['po_number']} was issued after approval", [cite])
        warnings = [] if to else [f"no email on record for {vendor_id}; PO issued but not mailed"]
        data = {"po_number": po["po_number"], "status": "issued", "amount_inr": po["amount_inr"],
                "vendor_id": vendor_id, "expected_delivery_date": po["expected_delivery_date"],
                "emailed": emailed}  # fmt: skip
        return b.build(data=data, breakdown=breakdown(1, 1, 1, 1), warnings=warnings)


# ---- update_delivery --------------------------------------------------------------------


class UpdateDeliveryInput(BaseModel):
    """A delivery status change reported by the site or vendor."""

    model_config = ConfigDict(extra="forbid")
    po_number: str
    status: Literal["dispatched", "delivered", "delayed"]
    new_eta: date | None = None
    note: str = ""


class UpdateDeliveryOutput(BaseModel):
    """What was recorded."""

    model_config = ConfigDict(extra="forbid")
    po_number: str
    status: str
    eta: str | None
    note: str
    recorded_on: str


class UpdateDelivery:
    """Records a delivery update against a PO."""

    name = "update_delivery"
    version = "1.0.0"
    description = "Record a delivery status or new ETA for a purchase order."
    input_model = UpdateDeliveryInput
    output_model = UpdateDeliveryOutput
    irreversible = False
    approval_action: str | None = None
    allowed_tools = _NO_TOOLS

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        assert isinstance(inp, UpdateDeliveryInput)  # noqa: S101 - validated by the executor
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        today = ctx.clock.now().date().isoformat()
        said = inp.note or f"{inp.po_number} marked {inp.status}"
        cite = b.cite("event", f"delivery-update/{inp.po_number}", said)
        b.claim("$.status", f"{inp.po_number} is {inp.status}", [cite])
        data = {"po_number": inp.po_number, "status": inp.status,
                "eta": inp.new_eta.isoformat() if inp.new_eta else None,
                "note": inp.note, "recorded_on": today}  # fmt: skip
        return b.build(data=data, breakdown=breakdown(1, 1, 1, 1))


# ---- check_delays -----------------------------------------------------------------------


class CheckDelaysInput(BaseModel):
    """Nothing to choose: it checks every PO known to the job."""

    model_config = ConfigDict(extra="forbid")


class CheckDelaysOutput(BaseModel):
    """Status of each PO against its delivery date."""

    model_config = ConfigDict(extra="forbid")
    pos: list[dict[str, Any]]


class CheckDelays:
    """Daily check: any PO past its (latest) ETA and not delivered is flagged."""

    name = "check_delays"
    needs = (
        "issue_po",
        "update_delivery",
    )  # skills whose results it reads; the planner wires them in
    version = "1.0.0"
    description = "Flag purchase orders that are past their expected delivery date."
    input_model = CheckDelaysInput
    output_model = CheckDelaysOutput
    irreversible = False
    approval_action: str | None = None
    allowed_tools = _NO_TOOLS

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        today = ctx.clock.now().date()
        state: dict[str, dict[str, Any]] = {}
        for env in ctx.upstream_from("issue_po"):
            d = env.data
            state[d["po_number"]] = {"po_number": d["po_number"], "status": "issued",
                                     "eta": d["expected_delivery_date"], "as_of": ""}  # fmt: skip
        for env in sorted(
            ctx.upstream_from("update_delivery"), key=lambda e: e.data["recorded_on"]
        ):
            d = env.data
            cur = state.setdefault(d["po_number"], {"po_number": d["po_number"], "eta": None})
            cur.update(status=d["status"], eta=d["eta"] or cur.get("eta"), as_of=d["recorded_on"])
        rows: list[dict[str, Any]] = []
        warnings: list[str] = []
        for po in state.values():
            eta = date.fromisoformat(po["eta"]) if po.get("eta") else None
            late = (today - eta).days if eta and po["status"] != "delivered" else 0
            row = {"po_number": po["po_number"], "status": po["status"], "eta": po.get("eta"),
                   "days_late": max(0, late), "delayed": late > 0}  # fmt: skip
            rows.append(row)
            cite = b.cite(
                "calculation",
                f"delay/{po['po_number']}",
                f"today {today} vs ETA {po.get('eta')}: {row['days_late']} days late",
            )
            b.claim(f"$.pos[{len(rows) - 1}].delayed", f"{po['po_number']} delay check", [cite])
            if row["delayed"]:
                warnings.append(f"{po['po_number']} is {late} days past its ETA")
        return b.build(data={"pos": rows}, breakdown=breakdown(1, 1, 1, 1), warnings=warnings)
