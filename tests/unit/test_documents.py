"""Document parsing and artifact storage."""

import io
from pathlib import Path

import openpyxl
import pytest
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Table

from silp_adapters.artifacts import ArtifactNotFound, LocalArtifactStore
from silp_adapters.documents import (
    DocumentError,
    parse_csv,
    parse_document,
    parse_pdf,
    parse_xlsx,
    sniff,
)


def make_xlsx() -> bytes:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "BOQ"
    sheet.append(["S.No", "Description", "Qty", "Unit"])
    sheet.append([1, "TMT bars Fe500D 12mm", 40.0, "MT"])
    sheet.append([None, None, None, None])  # blank rows are skipped
    sheet.append([2, "OPC 53 cement", 200, "Bag"])
    book.create_sheet("Notes").append(["Delivery to Block A"])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def make_pdf() -> bytes:
    out = io.BytesIO()
    table = Table([["Item", "Qty", "Unit"], ["Binding wire 18G", "500", "kg"]])
    table.setStyle([("GRID", (0, 0), (-1, -1), 0.5, "black")])
    SimpleDocTemplate(out, pagesize=A4).build([table])
    return out.getvalue()


def test_csv_rows_keep_their_line_numbers_and_skip_blank_lines() -> None:
    doc = parse_csv("﻿S.No,Description,Qty\r\n1,TMT 12mm,40\r\n,,\r\n2,Cement,200\r\n".encode())
    rows = doc.sections[0].rows
    assert [r.ref for r in rows] == ["row 1", "row 2", "row 4"]
    assert rows[1].cells == ("1", "TMT 12mm", "40")  # BOM stripped, header intact
    assert rows[1].text == "1 | TMT 12mm | 40"


def test_xlsx_sections_and_rows_with_whole_numbers_not_shown_as_floats() -> None:
    doc = parse_xlsx(make_xlsx())
    assert [s.name for s in doc.sections] == ["BOQ", "Notes"]
    boq = doc.sections[0].rows
    assert boq[1].ref == "sheet BOQ row 2" and boq[1].cells == (
        "1",
        "TMT bars Fe500D 12mm",
        "40",
        "MT",
    )
    assert boq[2].ref == "sheet BOQ row 4"  # blank row 3 skipped, numbering preserved
    assert "Delivery to Block A" in doc.full_text


def test_pdf_tables_become_rows_and_text_is_kept() -> None:
    doc = parse_pdf(make_pdf())
    page = doc.sections[0]
    assert page.name == "page 1"
    assert any(r.cells[0] == "Binding wire 18G" and r.cells[1] == "500" for r in page.rows)
    assert "Binding wire" in page.text


def test_dispatch_by_extension_and_unsupported_types() -> None:
    assert sniff("BOQ.XLSX") == "xlsx" and sniff("q.pdf") == "pdf"
    assert parse_document("a.csv", b"a,b\n1,2\n").kind == "csv"
    with pytest.raises(DocumentError, match="unsupported file type"):
        sniff("notes.docx")


def test_corrupt_files_raise_a_document_error_not_a_crash() -> None:
    with pytest.raises(DocumentError, match="cannot read XLSX"):
        parse_xlsx(b"not a zip")
    with pytest.raises(DocumentError, match="cannot read PDF"):
        parse_pdf(b"%PDF-broken")
    with pytest.raises(DocumentError, match="not valid UTF-8"):
        parse_csv(b"\xff\xfe\x00bad")


async def test_artifact_store_round_trip_and_missing_ids(tmp_path: Path) -> None:
    store = LocalArtifactStore(tmp_path / "art")
    doc_id = await store.put("../../etc/boq.csv", b"a,b\n", "text/csv")
    art = await store.get(doc_id)
    assert (art.name, art.mime, art.data) == ("boq.csv", "text/csv", b"a,b\n")  # path stripped
    with pytest.raises(ArtifactNotFound):
        await store.get("01NOSUCHDOCUMENT0000000000")
    with pytest.raises(ArtifactNotFound):
        await store.get("../../etc/passwd")
