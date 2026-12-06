"""draft_rfq, send_rfq and parse_quote."""

import io
from datetime import date
from pathlib import Path

import openpyxl
import pytest

from silp_adapters.artifacts import LocalArtifactStore
from silp_core.trust import enforce_citations
from silp_schemas import SilpEnvelope
from silp_skills.rfq_manager import (
    DraftRfq,
    DraftRfqInput,
    DraftRfqOutput,
    ParseQuote,
    ParseQuoteInput,
    ParseQuoteOutput,
    SendRfq,
    SendRfqInput,
    SendRfqOutput,
)
from support_pipeline import NullMail, bom_env, bom_item, context, vendor, vendors_env

BOM = bom_env(
    [
        {**bom_item("L1", 40, "mt"), "description": "TMT bars", "spec": "Fe500D 12mm"},
        {**bom_item("L2", 200, "bag", bag_kg=50), "description": "OPC 53 grade cement"},
    ]
)
VENDORS = vendors_env(
    [
        vendor("A", "Sample — Acme Steel", "sales@acme.example"),
        vendor("B", "Sample — No Email Co", None),
        vendor("C", "Sample — City Supply", "orders@city.example"),
    ]
)
ASK = DraftRfqInput(
    project_name="Block A office", delivery_location="Baner, Pune", required_by=date(2027, 1, 20)
)


async def drafted(
    tmp_path: Path, vendors: SilpEnvelope = VENDORS
) -> tuple[SilpEnvelope, LocalArtifactStore]:
    store = LocalArtifactStore(tmp_path / "art")
    env = await DraftRfq(store).run(context([BOM, vendors]), ASK)
    return env, store


async def test_draft_addresses_only_vendors_with_an_email_and_says_who_was_skipped(
    tmp_path: Path,
) -> None:
    env, store = await drafted(tmp_path)
    DraftRfqOutput.model_validate(env.data)  # T-SCHEMA-01
    enforce_citations(env)
    assert [r["vendor_id"] for r in env.data["recipients"]] == ["A", "C"]
    assert env.data["skipped"] == [
        {"vendor_id": "B", "name": "Sample — No Email Co", "reason": "no email address on record"}
    ]
    assert any("No Email Co skipped" in w for w in env.warnings)
    body = env.data["emails"][0]["body"]
    assert body.startswith("Dear Sample — Acme Steel,")
    assert "Block A office" in body and "Baner, Pune" in body and "20 Jan 2027" in body
    assert (
        "L1. TMT bars (Fe500D 12mm): 40.0 mt" in body
        and "L2. OPC 53 grade cement: 200.0 bag" in body
    )
    assert env.data["emails"][0]["to"] == "sales@acme.example"
    sheet = openpyxl.load_workbook(
        io.BytesIO((await store.get(env.data["attachment_document_id"])).data)
    )["BOQ"]
    assert [r[0] for r in sheet.iter_rows(values_only=True)] == ["Line", "L1", "L2"]


async def test_draft_is_reversible_and_its_id_is_stable_across_retries(tmp_path: Path) -> None:
    first, _ = await drafted(tmp_path)
    again, _ = await drafted(tmp_path)
    assert DraftRfq.irreversible is False and DraftRfq.approval_action is None
    assert first.data["rfq_id"] == again.data["rfq_id"] == "RFQ-01TASK"


async def test_draft_without_inputs_or_recipients_asks_a_human(tmp_path: Path) -> None:
    store = LocalArtifactStore(tmp_path / "art")
    missing = await DraftRfq(store).run(context([BOM]), ASK)
    assert missing.status == "needs_human"
    nobody = vendors_env([vendor("B", "No Email", None)])
    env = await DraftRfq(store).run(context([BOM, nobody]), ASK)
    assert env.status == "needs_human" and "email" in (env.handoff.question if env.handoff else "")


async def test_send_mails_each_vendor_once_even_when_the_task_is_retried(tmp_path: Path) -> None:
    draft, _ = await drafted(tmp_path)
    ctx = context([draft])
    mail = ctx.mail
    assert isinstance(mail, NullMail)
    first = await SendRfq().run(ctx, SendRfqInput())
    SendRfqOutput.model_validate(first.data)
    enforce_citations(first)
    assert [(s["vendor_id"], s["sent_now"]) for s in first.data["sent"]] == [
        ("A", True),
        ("C", True),
    ]
    assert set(mail.sent) == {"idem-key:A", "idem-key:C"}
    retry = await SendRfq().run(ctx, SendRfqInput())  # same idempotency key: crash-and-retry
    assert [s["sent_now"] for s in retry.data["sent"]] == [False, False]
    assert len(mail.sent) == 2  # nothing was sent twice
    assert "not sent again" in retry.claims[0].text


async def test_send_is_irreversible_and_gated_by_the_send_rfq_policy_action() -> None:
    assert SendRfq.irreversible is True and SendRfq.approval_action == "send_rfq"
    env = await SendRfq().run(context([]), SendRfqInput())
    assert env.status == "needs_human"


# ---- parse_quote -------------------------------------------------------------------------


def quote_xlsx(rows: list[list[object]]) -> bytes:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    for row in rows:
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


HEADER = ["Item", "Rate", "Unit", "GST %", "Freight", "Lead time (days)"]
QUOTE = [
    ["Quotation - Sample — Acme Steel"],
    ["Valid till 15-Dec-2026"],
    ["Excludes: unloading, insurance"],
    HEADER,
    ["TMT bars Fe500D 12mm", "58,400", "MT", "18%", 12000, 10],
    ["OPC 53 cement", "380/bag", "", 28, 0, 3],
    ["Decorative bricks", 10, "nos", 12, 0, 2],  # not in the BOQ
]


async def parse(tmp_path: Path, rows: list[list[object]], *, today_ok: bool = True) -> SilpEnvelope:
    store = LocalArtifactStore(tmp_path / "art")
    doc_id = await store.put("quote.xlsx", quote_xlsx(rows), "application/octet-stream")
    inp = ParseQuoteInput(vendor_id="A", vendor_name="Sample — Acme Steel", document_id=doc_id)
    return await ParseQuote(store).run(context([BOM]), inp)


async def test_quote_rows_are_matched_to_boq_lines_with_units_gst_and_lead_times(
    tmp_path: Path,
) -> None:
    env = await parse(tmp_path, QUOTE)
    ParseQuoteOutput.model_validate(env.data)  # T-SCHEMA-01
    enforce_citations(env)
    q = env.data["quote"]
    assert q["vendor_id"] == "A" and q["validity_date"] == "2026-12-15"
    assert q["exclusions"] == ["unloading", "insurance"]
    tmt, cement = q["items"]
    assert (
        tmt["line_id"],
        tmt["unit_price"],
        tmt["unit"],
        tmt["gst_pct"],
        tmt["freight"],
        tmt["lead_time_days"],
    ) == ("L1", 58400.0, "mt", 18.0, 12000.0, 10)
    assert (cement["line_id"], cement["unit_price"], cement["unit"], cement["gst_pct"]) == (
        "L2",
        380.0,
        "bag",
        28.0,
    )
    assert env.data["unmatched_rows"] == ["Decorative bricks | 10 | nos | 12 | 0 | 2"]
    assert any("did not match" in w for w in env.warnings)
    assert env.confidence_breakdown.source_coverage == 1.0
    assert env.citations[0].snippet.startswith("TMT bars Fe500D 12mm | 58,400")


async def test_a_row_matching_two_lines_equally_is_not_guessed(tmp_path: Path) -> None:
    twin_bom = bom_env([{**bom_item("L1", 1, "mt"), "description": "TMT bars 12mm"},
                        {**bom_item("L2", 1, "mt"), "description": "TMT bars 16mm"}])  # fmt: skip
    store = LocalArtifactStore(tmp_path / "art")
    doc_id = await store.put(
        "q.xlsx", quote_xlsx([HEADER, ["TMT bars", 58000, "MT", 18, 0, 5]]), "x"
    )
    inp = ParseQuoteInput(vendor_id="A", vendor_name="A", document_id=doc_id)
    env = await ParseQuote(store).run(context([twin_bom]), inp)
    assert env.status == "needs_human"  # nothing could be placed safely


async def test_pasted_csv_rows_with_explicit_line_ids(tmp_path: Path) -> None:
    text = "Line,Rate,Unit,GST,Lead days\nL1,58000,MT,18,7\nL2,380,bag,28,3\n"
    inp = ParseQuoteInput(vendor_id="B", vendor_name="B", text=text)
    env = await ParseQuote(LocalArtifactStore(tmp_path / "a")).run(context([BOM]), inp)
    assert [(i["line_id"], i["lead_time_days"]) for i in env.data["quote"]["items"]] == [
        ("L1", 7),
        ("L2", 3),
    ]


async def test_a_delivery_promise_in_the_document_fills_missing_lead_times(tmp_path: Path) -> None:
    rows = [["Delivery within 9 days of order"], ["Line", "Rate", "Unit"], ["L1", 58000, "MT"]]
    env = await parse(tmp_path, rows)
    assert env.data["quote"]["items"][0]["lead_time_days"] == 9


async def test_an_expired_quote_is_flagged(tmp_path: Path) -> None:
    rows = [["Valid till 01-01-2020"], *QUOTE[3:5]]
    env = await parse(tmp_path, rows)
    assert any("expired on 2020-01-01" in w for w in env.warnings)


async def test_a_file_with_no_priced_rows_asks_a_human(tmp_path: Path) -> None:
    env = await parse(tmp_path, [["Thanks for your enquiry. We will revert soon."]])
    assert env.status == "needs_human" and env.handoff is not None
    assert env.data["quote"]["items"] == []


def test_exactly_one_source_is_required() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        ParseQuoteInput(vendor_id="A", vendor_name="A")
