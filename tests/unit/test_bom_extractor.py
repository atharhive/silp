"""bom_extractor: deterministic parsing, model structuring with agreement and grounding."""

import io
from pathlib import Path

import openpyxl
import pytest

from silp_adapters.artifacts import LocalArtifactStore
from silp_core.trust import enforce_citations
from silp_skills.bom_extractor import BomExtractor, BomInput, BomOutput
from silp_skills.bom_extractor.skill import MessyItem, MessyRows
from support_llm import FakeStructuredLLM
from support_pipeline import context

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def boq_xlsx(rows: list[list[object]]) -> bytes:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "BOQ"
    for row in rows:
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


HEADER = ["S.No", "Item Description", "Specification", "Qty", "Unit"]
CLEAN = [
    HEADER,
    ["5.9.1", "TMT bars", "Fe500D 12mm", 40, "MT"],
    ["2", "OPC 53 grade cement", "", 200, "Bags"],
    ["3", "River sand", "", "1,200", "cft"],
]


async def extract(
    tmp_path: Path,
    *,
    data: bytes | None = None,
    name: str = "boq.xlsx",
    text: str | None = None,
    llm: FakeStructuredLLM | None = None,
):  # type: ignore[no-untyped-def]
    store = LocalArtifactStore(tmp_path / "art")
    doc_id = await store.put(name, data, XLSX) if data is not None else None
    skill = BomExtractor(store, llm)
    return await skill.run(context(), BomInput(project_id="01P", document_id=doc_id, text=text))


async def test_clean_spreadsheet_is_read_without_a_model_and_every_line_is_cited(
    tmp_path: Path,
) -> None:
    env = await extract(tmp_path, data=boq_xlsx(CLEAN))
    assert env.status == "ok" and env.usage.cost_usd == 0
    BomOutput.model_validate(env.data)  # T-SCHEMA-01
    enforce_citations(env)
    tmt, cement, sand = env.data["items"]
    assert (tmt["line_id"], tmt["description"], tmt["quantity"], tmt["unit"]) == (
        "L1",
        "TMT bars",
        40,
        "mt",
    )
    assert tmt["spec"] == "Fe500D 12mm" and tmt["is_code"] is True and tmt["category"] == "steel"
    assert tmt["source_ref"]["ref"] == "sheet BOQ row 2" and tmt["source_ref"]["section"] == "BOQ"
    assert (cement["unit"], cement["bag_kg"], cement["category"]) == ("bag", 50.0, "cement")
    assert sand["quantity"] == 1200 and sand["unit"] == "cft"  # Indian thousands separator
    assert len(env.claims) == 3 and env.citations[0].snippet.startswith("5.9.1 | TMT bars")
    assert env.confidence_breakdown.parse_quality == 1.0 and env.confidence > 0.9


async def test_pasted_text_in_both_common_orders(tmp_path: Path) -> None:
    text = "40 MT TMT bars Fe500D 12mm\nOPC cement - 200 bags\n3. 1,500 kg binding wire 18G"
    env = await extract(tmp_path, text=text)
    got = [(i["description"], i["quantity"], i["unit"]) for i in env.data["items"]]
    assert got == [
        ("TMT bars Fe500D 12mm", 40, "mt"),
        ("OPC cement", 200, "bag"),
        ("binding wire 18G", 1500, "kg"),
    ]
    assert env.data["items"][0]["source_ref"]["document_id"] == "pasted-text"


async def test_a_pdf_table_is_parsed_like_a_spreadsheet(tmp_path: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table

    out = io.BytesIO()
    table = Table([["Item", "Qty", "Unit"], ["Binding wire 18G", "500", "kg"]])
    table.setStyle([("GRID", (0, 0), (-1, -1), 0.5, "black")])
    SimpleDocTemplate(out, pagesize=A4).build([table])
    env = await extract(tmp_path, data=out.getvalue(), name="boq.pdf")
    (item,) = env.data["items"]
    assert (item["description"], item["quantity"], item["unit"]) == ("Binding wire 18G", 500, "kg")
    assert item["source_ref"]["section"] == "page 1"


MESSY = [
    HEADER,
    ["1", "TMT bars", "Fe500D", 40, "MT"],
    ["2", "Steel plates 10mm", "", "forty", "tonnes approx"],
]


def messy_answer(
    qty: str | float = "40", unit: str = "tonnes", desc: str = "Steel plates 10mm"
) -> MessyRows:
    return MessyRows(items=[MessyItem(index=1, description=desc, quantity=qty, unit=unit)])


async def test_messy_rows_are_structured_by_the_model_when_two_samples_agree(
    tmp_path: Path,
) -> None:
    rows = [
        HEADER,
        ["1", "TMT bars", "", 40, "MT"],
        ["2", "Steel plates 10mm", "", "40", "tonnes approx"],
    ]
    llm = FakeStructuredLLM([messy_answer(), messy_answer()])
    env = await extract(tmp_path, data=boq_xlsx(rows), llm=llm)
    assert [i["description"] for i in env.data["items"]] == ["TMT bars", "Steel plates 10mm"]
    assert env.data["items"][1]["unit"] == "mt"
    assert len(llm.calls) == 2 and env.usage.cost_usd == pytest.approx(0.02)
    assert env.confidence_breakdown.parse_quality == 0.5  # one of two rows read by the parser
    assert env.confidence_breakdown.self_consistency == 1.0
    enforce_citations(env)


async def test_disagreeing_samples_drop_the_row_and_lower_confidence(tmp_path: Path) -> None:
    rows = [
        HEADER,
        ["1", "TMT bars", "", 40, "MT"],
        ["2", "Steel plates 10mm", "", "40", "tonnes approx"],
    ]
    llm = FakeStructuredLLM([messy_answer("40"), messy_answer("45")])
    env = await extract(tmp_path, data=boq_xlsx(rows), llm=llm)
    assert [i["description"] for i in env.data["items"]] == ["TMT bars"]
    assert env.data["unparsed_rows"] == ["2 | Steel plates 10mm | 40 | tonnes approx"]
    assert any("could not be read" in w for w in env.warnings)
    assert env.confidence_breakdown.self_consistency == 0.0


async def test_a_quantity_the_model_invented_is_rejected_even_if_both_samples_agree(
    tmp_path: Path,
) -> None:  # T-GROUND-02
    rows = [
        HEADER,
        ["1", "TMT bars", "", 40, "MT"],
        ["2", "Steel plates 10mm", "", "40", "tonnes approx"],
    ]
    invented = messy_answer("400")  # the row says 40, not 400
    llm = FakeStructuredLLM([invented, invented])
    env = await extract(tmp_path, data=boq_xlsx(rows), llm=llm)
    assert [i["description"] for i in env.data["items"]] == ["TMT bars"]


async def test_a_description_the_model_made_up_is_rejected(tmp_path: Path) -> None:
    rows = [
        HEADER,
        ["1", "TMT bars", "", 40, "MT"],
        ["2", "Steel plates 10mm", "", "40", "tonnes approx"],
    ]
    llm = FakeStructuredLLM(
        [
            messy_answer(desc="Premium imported titanium"),
            messy_answer(desc="Premium imported titanium"),
        ]
    )
    env = await extract(tmp_path, data=boq_xlsx(rows), llm=llm)
    assert len(env.data["items"]) == 1


async def test_without_a_model_messy_rows_are_reported_not_guessed(tmp_path: Path) -> None:
    rows = [
        HEADER,
        ["1", "TMT bars", "", 40, "MT"],
        ["2", "Steel plates 10mm", "", "forty", "tonnes"],
    ]
    env = await extract(tmp_path, data=boq_xlsx(rows))
    assert len(env.data["items"]) == 1 and len(env.data["unparsed_rows"]) == 1
    assert env.confidence_breakdown.parse_quality == 0.5


async def test_a_document_with_no_items_asks_a_human(tmp_path: Path) -> None:
    env = await extract(tmp_path, text="Please supply materials soon.\nThanks")
    assert env.status == "needs_human" and env.handoff is not None and env.data["items"] == []


def test_exactly_one_source_is_required() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        BomInput(project_id="p")
    with pytest.raises(ValueError, match="exactly one"):
        BomInput(project_id="p", document_id="d", text="t")
