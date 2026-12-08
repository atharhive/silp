"""draft_rfq (reversible): one email per vendor that has an address, plus a BOQ spreadsheet."""

import io
from datetime import date
from typing import Any

import openpyxl
from pydantic import BaseModel, ConfigDict, Field

from silp_core.skills import SkillContext
from silp_core.skills.ports import ArtifactPort
from silp_prompts import render
from silp_schemas import Handoff, SilpEnvelope
from silp_skills.builder import EnvelopeBuilder, breakdown
from silp_skills.config import SkillsConfig
from silp_skills.shapes import BomItem

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class DraftRfqInput(BaseModel):
    """Who is asking, for what site, and by when the material is needed."""

    model_config = ConfigDict(extra="forbid")
    project_name: str = Field(min_length=1)
    delivery_location: str = Field(min_length=1)
    required_by: date
    contact_name: str = "Procurement team"
    notes: str = ""


class DraftRfqOutput(BaseModel):
    """The drafted RFQ: what will be sent, and to whom."""

    model_config = ConfigDict(extra="forbid")
    rfq_id: str
    subject: str
    emails: list[dict[str, str]]
    recipients: list[dict[str, str]]
    skipped: list[dict[str, str]] = Field(default_factory=list)
    attachment_document_id: str


class DraftRfq:
    """Drafts, and never sends. Sending is a separate, approved step."""

    name = "draft_rfq"
    needs = (
        "bom_extractor",
        "vendor_discovery",
    )  # skills whose results it reads; the planner wires them in
    version = "1.0.0"
    description = (
        "Draft request-for-quotation emails for the extracted BOQ to the discovered vendors."
    )
    input_model = DraftRfqInput
    output_model = DraftRfqOutput
    irreversible = False
    approval_action: str | None = None
    allowed_tools: list[str] = []  # noqa: RUF012 - read-only

    def __init__(self, artifacts: ArtifactPort, config: SkillsConfig | None = None) -> None:
        self._artifacts = artifacts
        self._cfg = config or SkillsConfig()

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        assert isinstance(inp, DraftRfqInput)  # noqa: S101 - validated by the executor
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        boms, discoveries = (
            ctx.upstream_from("bom_extractor"),
            ctx.upstream_from("vendor_discovery"),
        )
        if not boms or not discoveries:
            return b.build(
                data={},
                breakdown=breakdown(0, 1, 1, 0),
                status="needs_human",
                handoff=Handoff(
                    question="I need both a bill of materials and a vendor list before drafting "
                    "an RFQ, and one of them is missing from the plan.",
                    options=["Add the missing step", "Cancel the job"],
                ),
            )
        items = [BomItem.model_validate(i) for env in boms for i in env.data["items"]]
        vendors = [v for env in discoveries for v in env.data["vendors"]]
        rfq_id = f"RFQ-{ctx.task_id[-8:]}"
        subject = f"Request for quotation {rfq_id}: {inp.project_name}"
        required = inp.required_by.strftime("%d %b %Y")
        emails: list[dict[str, str]] = []
        recipients: list[dict[str, str]] = []
        skipped: list[dict[str, str]] = []
        for vendor in vendors:
            if not vendor.get("email"):
                skipped.append({"vendor_id": vendor["vendor_id"], "name": vendor["name"],
                                "reason": "no email address on record"})  # fmt: skip
                continue
            body = render(
                "rfq_email", vendor_name=vendor["name"], project_name=inp.project_name,
                delivery_location=inp.delivery_location, required_by=required,
                items=[i.model_dump() for i in items], notes=inp.notes,
                contact_name=inp.contact_name,
            )  # fmt: skip
            emails.append(
                {
                    "vendor_id": vendor["vendor_id"],
                    "to": vendor["email"],
                    "subject": subject,
                    "body": body,
                }
            )
            recipients.append(
                {"vendor_id": vendor["vendor_id"], "name": vendor["name"], "email": vendor["email"]}
            )
        if not recipients:
            return b.build(
                data={"rfq_id": rfq_id, "subject": subject, "emails": [], "recipients": [],
                      "skipped": skipped, "attachment_document_id": ""},
                breakdown=breakdown(0, 1, 1, 1),
                status="needs_human",
                handoff=Handoff(
                    question="None of the vendors has an email address on record, so I cannot "
                    "send the RFQ. Can you provide contact emails?",
                    options=["I will add vendor emails", "Cancel the job"],
                ),
            )  # fmt: skip
        doc_id = await self._artifacts.put(f"{rfq_id}-boq.xlsx", _boq_xlsx(items), XLSX)
        data: dict[str, Any] = {
            "rfq_id": rfq_id, "subject": subject, "emails": emails, "recipients": recipients,
            "skipped": skipped, "attachment_document_id": doc_id,
        }  # fmt: skip
        for n, rec in enumerate(recipients):
            source = next(v for v in vendors if v["vendor_id"] == rec["vendor_id"])
            quote = source["evidence"][0]["snippet"] if source["evidence"] else rec["name"]
            cite = b.cite("event", f"vendor_discovery/{rec['vendor_id']}", quote)
            b.claim(
                f"$.recipients[{n}]", f"RFQ addressed to {rec['name']} at {rec['email']}", [cite]
            )
        warnings = [f"{s['name']} skipped: {s['reason']}" for s in skipped]
        return b.build(
            data=data,
            breakdown=breakdown(len(recipients) / len(vendors), 1.0, 1.0, 1.0),
            weights=self._cfg.confidence_for(self.name),
            warnings=warnings,
        )


def _boq_xlsx(items: list[BomItem]) -> bytes:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None  # noqa: S101
    sheet.title = "BOQ"
    sheet.append(["Line", "Description", "Specification", "Quantity", "Unit"])
    for i in items:
        sheet.append([i.line_id, i.description, i.spec, i.quantity, i.unit])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
