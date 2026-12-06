"""PO skills on their own: draft contents, issuing, delivery updates and delay checks."""

from datetime import timedelta

from silp_adapters.vendor_history import StaticVendorHistory
from silp_core.trust import enforce_citations
from silp_skills.po_manager import (
    CheckDelays,
    CheckDelaysInput,
    CheckDelaysOutput,
    DraftPo,
    DraftPoInput,
    DraftPoOutput,
    IssuePo,
    IssuePoInput,
    IssuePoOutput,
    UpdateDelivery,
    UpdateDeliveryInput,
    UpdateDeliveryOutput,
)
from support import StepClock
from support_pipeline import (
    NullMail,
    bom_env,
    bom_item,
    context,
    leveler_env,
    quote_env,
    quote_item,
)

BOM = bom_env([{**bom_item("L1", 40, "mt"), "description": "TMT bars"}])
QUOTE = quote_env("A", "Sample — Acme Steel", [quote_item("L1", 58000, "mt", lead=9)])
LEVEL = leveler_env("A", {"A": 2_400_000.0, "C": 2_500_000.0})
ASK = DraftPoInput(delivery_address="Baner, Pune")


async def test_draft_takes_the_vendor_and_amount_from_the_levelled_comparison() -> None:
    ctx = context([BOM, QUOTE, LEVEL])
    env = await DraftPo(StaticVendorHistory({"A"})).run(ctx, ASK)
    DraftPoOutput.model_validate(env.data)  # T-SCHEMA-01
    enforce_citations(env)
    d = env.data
    assert d["vendor"] == {"vendor_id": "A", "name": "Sample — Acme Steel"}
    assert d["amount_inr"] == 2_400_000.0 and d["first_time_vendor"] is False
    assert d["po_number"] == "PO-01TASK"[:3] + "01TASK"[-8:]
    assert d["expected_delivery_date"] == (ctx.clock.now().date() + timedelta(days=9)).isoformat()
    assert d["lines"][0]["description"] == "TMT bars" and d["lines"][0]["line_total"] == 2_400_000.0
    assert DraftPo.irreversible is False


async def test_an_unknown_vendor_is_first_time_and_the_draft_warns() -> None:
    env = await DraftPo(StaticVendorHistory()).run(context([BOM, QUOTE, LEVEL]), ASK)
    assert env.data["first_time_vendor"] is True and env.warnings


async def test_draft_without_a_recommendation_asks_a_human() -> None:
    env = await DraftPo(StaticVendorHistory()).run(context([BOM, QUOTE]), ASK)
    assert env.status == "needs_human" and env.handoff is not None


async def test_issue_mails_the_vendor_once_and_reports_when_it_could_not() -> None:
    draft = await DraftPo(StaticVendorHistory({"A"})).run(context([BOM, QUOTE, LEVEL]), ASK)
    ctx = context([draft])
    env = await IssuePo({"A": "orders@acme.example"}).run(ctx, IssuePoInput())
    IssuePoOutput.model_validate(env.data)  # T-SCHEMA-01
    enforce_citations(env)
    assert env.data["status"] == "issued" and env.data["emailed"] is True
    assert isinstance(ctx.mail, NullMail) and set(ctx.mail.sent) == {"idem-key:A"}
    assert "₹2400000.0" in ctx.mail.sent["idem-key:A"].body
    again = await IssuePo({"A": "orders@acme.example"}).run(ctx, IssuePoInput())
    assert again.data["emailed"] is False and len(ctx.mail.sent) == 1  # retry sends nothing
    nomail = await IssuePo().run(context([draft]), IssuePoInput())
    assert nomail.data["emailed"] is False and "not mailed" in nomail.warnings[0]


async def test_issue_is_irreversible_and_derives_its_approval_context_from_the_draft() -> None:
    skill = IssuePo()
    assert skill.irreversible and skill.approval_action == "issue_po"
    draft = await DraftPo(StaticVendorHistory()).run(context([BOM, QUOTE, LEVEL]), ASK)
    assert skill.approval_context({"t": draft}) == {
        "amount_inr": 2_400_000.0,
        "first_time_vendor": True,
    }
    # With no verified draft the policy gets the strictest possible context, not a free pass.
    assert skill.approval_context({})["amount_inr"] >= 10**12
    assert (await skill.run(context([]), IssuePoInput())).status == "needs_human"


async def test_delivery_updates_and_the_daily_delay_check() -> None:
    clock = StepClock(step=timedelta(0))
    today = clock.now().date()
    draft = await DraftPo(StaticVendorHistory({"A"})).run(context([BOM, QUOTE, LEVEL], clock), ASK)
    issued = await IssuePo({"A": "o@a.example"}).run(context([draft], clock), IssuePoInput())
    po = issued.data["po_number"]
    assert issued.data["expected_delivery_date"] == (today + timedelta(days=9)).isoformat()

    update = await UpdateDelivery().run(
        context([], clock),
        UpdateDeliveryInput(
            po_number=po,
            status="delayed",
            new_eta=today - timedelta(days=3),
            note="truck breakdown",
        ),
    )
    UpdateDeliveryOutput.model_validate(update.data)
    enforce_citations(update)

    late = await CheckDelays().run(context([issued, update], clock), CheckDelaysInput())
    CheckDelaysOutput.model_validate(late.data)
    enforce_citations(late)
    assert late.data["pos"] == [
        {
            "po_number": po,
            "status": "delayed",
            "eta": (today - timedelta(days=3)).isoformat(),
            "days_late": 3,
            "delayed": True,
        }
    ]
    assert late.warnings == [f"{po} is 3 days past its ETA"]

    done = await UpdateDelivery().run(
        context([], clock), UpdateDeliveryInput(po_number=po, status="delivered")
    )
    fine = await CheckDelays().run(context([issued, update, done], clock), CheckDelaysInput())
    assert fine.data["pos"][0]["delayed"] is False and fine.warnings == []
