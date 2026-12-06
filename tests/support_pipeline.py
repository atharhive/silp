"""Builders for upstream envelopes (BOM, parsed quotes) used by skill tests."""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from envelope_factory import make_envelope
from silp_core.skills import Mail, SkillContext
from silp_schemas import SilpEnvelope
from support import StepClock


class NullMail:
    """Records mails; the first send with a key wins (like the real adapter)."""

    def __init__(self) -> None:
        self.sent: dict[str, Mail] = {}

    async def send(self, mail: Mail, idempotency_key: str) -> bool:
        if idempotency_key in self.sent:
            return False
        self.sent[idempotency_key] = mail
        return True


def bom_env(items: Sequence[dict[str, Any]], confidence: float = 0.9) -> SilpEnvelope:
    return make_envelope(
        skill="bom_extractor", data={"items": list(items)}, claims=[], citations=[],
        confidence=confidence,
    )  # fmt: skip


def quote_env(
    vendor_id: str, name: str, items: Sequence[dict[str, Any]], confidence: float = 0.9
) -> SilpEnvelope:
    quote = {"vendor_id": vendor_id, "vendor_name": name, "items": list(items)}
    return make_envelope(
        skill="parse_quote", data={"quote": quote}, claims=[], citations=[], confidence=confidence
    )


def bom_item(line_id: str, qty: float, unit: str, **kw: Any) -> dict[str, Any]:
    return {
        "line_id": line_id,
        "description": f"item {line_id}",
        "quantity": qty,
        "unit": unit,
        **kw,
    }


def quote_item(line_id: str, price: float, unit: str, lead: int = 5, **kw: Any) -> dict[str, Any]:
    return {"line_id": line_id, "unit_price": price, "unit": unit, "lead_time_days": lead, **kw}


def context(upstream: Sequence[SilpEnvelope] = (), clock: StepClock | None = None) -> SkillContext:
    return SkillContext(
        clock=clock or StepClock(step=timedelta(0)),
        mail=NullMail(),
        trace_id="01TRACE",
        job_id="01JOB",
        task_id="01TASK",
        idempotency_key="idem-key",
        upstream={f"01UP{i}": e for i, e in enumerate(upstream)},
    )


def vendors_env(vendors: Sequence[dict[str, Any]]) -> SilpEnvelope:
    return make_envelope(
        skill="vendor_discovery", data={"vendors": list(vendors)}, claims=[], citations=[]
    )


def vendor(vendor_id: str, name: str, email: str | None = "v@example.test") -> dict[str, Any]:
    return {
        "vendor_id": vendor_id, "name": name, "email": email,
        "evidence": [{"snippet": f"{name}, Pune. GSTIN listed.", "url": None}],
    }  # fmt: skip


def leveler_env(
    winner: str, totals: dict[str, float], lines: Sequence[str] = ("L1",)
) -> SilpEnvelope:
    """A bid_leveler envelope recommending `winner`; every vendor in `totals` priced every line."""
    rows = [
        {"line_id": line, "per_vendor": {
            v: {"landed_unit_cost": t / len(lines) / 10, "landed_total": t / len(lines), "gaps": []}
            for v, t in totals.items()}}
        for line in lines
    ]  # fmt: skip
    recommendation = {"vendor_id": winner, "rationale": "x", "confidence": 0.9}
    cmp = {"rows": rows, "totals": totals, "recommendation": recommendation}
    return make_envelope(
        skill="bid_leveler", data={"comparison": cmp}, claims=[], citations=[], confidence=0.9
    )
