"""send_rfq (irreversible): mails the drafted RFQ once per vendor, safe to retry after a crash."""

from typing import Any

from pydantic import BaseModel, ConfigDict

from silp_core.skills import Mail, SkillContext
from silp_schemas import Handoff, SilpEnvelope
from silp_skills.builder import EnvelopeBuilder, breakdown


class SendRfqInput(BaseModel):
    """No choices here: what is sent is what draft_rfq produced and a human approved."""

    model_config = ConfigDict(extra="forbid")


class SendRfqOutput(BaseModel):
    """Per vendor: whether the email went out in this run."""

    model_config = ConfigDict(extra="forbid")
    rfq_id: str
    sent: list[dict[str, Any]]


class SendRfq:
    """Sends each drafted email; the idempotency key is per vendor, so retries never double-send."""

    name = "send_rfq"
    needs = ("draft_rfq",)  # skills whose results it reads; the planner wires them in
    version = "1.0.0"
    description = "Send the approved RFQ emails to vendors."
    input_model = SendRfqInput
    output_model = SendRfqOutput
    irreversible = True
    approval_action: str | None = "send_rfq"
    allowed_tools: list[str] = ["mail"]  # noqa: RUF012 - fixed

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        drafts = ctx.upstream_from("draft_rfq")
        if not drafts:
            return b.build(
                data={"rfq_id": "", "sent": []},
                breakdown=breakdown(0, 1, 1, 0),
                status="needs_human",
                handoff=Handoff(
                    question="There is no drafted RFQ to send.",
                    options=["Add the drafting step", "Cancel the job"],
                ),
            )
        draft = drafts[0].data
        sent: list[dict[str, Any]] = []
        for n, email in enumerate(draft["emails"]):
            key = f"{ctx.idempotency_key}:{email['vendor_id']}"
            fresh = await ctx.mail.send(Mail(email["to"], email["subject"], email["body"]), key)
            sent.append({"vendor_id": email["vendor_id"], "to": email["to"], "sent_now": fresh})
            cite = b.cite("event", f"mail/{key}", f"{email['subject']} to {email['to']}")
            note = "sent" if fresh else "had already been sent earlier; not sent again"
            b.claim(f"$.sent[{n}]", f"RFQ to {email['to']} {note}", [cite])
        return b.build(
            data={"rfq_id": draft["rfq_id"], "sent": sent}, breakdown=breakdown(1, 1, 1, 1)
        )
