"""Pure helpers behind the web console: CSV export, file previews and percentiles."""

import csv
import io
import json

import openpyxl

from silp_services.reports import audit_csv, percentile, preview_rows


def test_audit_csv_has_one_row_per_event_with_the_payload_as_json() -> None:
    events = [
        {"seq": 7, "ts": "2026-12-06T10:00:00+00:00", "type": "job_created", "actor": "u1",
         "job_id": "J1", "task_id": None, "payload": {"text": "Need 40 MT TMT, Baner"}},
    ]  # fmt: skip
    rows = list(csv.reader(io.StringIO(audit_csv(events))))
    assert rows[0] == ["seq", "time", "type", "actor", "job_id", "task_id", "payload"]
    assert rows[1][:6] == ["7", "2026-12-06T10:00:00+00:00", "job_created", "u1", "J1", ""]
    assert json.loads(rows[1][6]) == {"text": "Need 40 MT TMT, Baner"}  # commas survive quoting


def test_audit_csv_neutralises_spreadsheet_formulas() -> None:
    evil = {
        "seq": 1, "ts": "t", "type": '=HYPERLINK("http://evil")', "actor": "+cmd",
        "job_id": None, "task_id": None, "payload": {},
    }  # fmt: skip
    row = list(csv.reader(io.StringIO(audit_csv([evil]))))[1]
    assert row[2].startswith("'=") and row[3].startswith("'+")  # opens as text, not a formula


def test_csv_preview_is_capped() -> None:
    data = ("a,b,c\n" + "\n".join(f"{i},x,y" for i in range(200))).encode()
    p = preview_rows("boq.csv", data, max_rows=10)
    assert p["kind"] == "table" and p["columns"] == ["a", "b", "c"]
    assert len(p["rows"]) == 10 and p["total_rows"] == 200 and p["truncated"] is True


def test_xlsx_preview_reads_the_first_sheet() -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Vendor", "Total"])
    ws.append(["Acme", 3142146.5])
    buf = io.BytesIO()
    wb.save(buf)
    p = preview_rows("q.xlsx", buf.getvalue())
    assert p["columns"] == ["Vendor", "Total"] and p["rows"] == [["Acme", 3142146.5]]
    assert p["truncated"] is False


def test_pdf_and_unknown_files_have_no_table_preview() -> None:
    assert preview_rows("a.pdf", b"%PDF-1.4")["kind"] == "pdf"
    assert preview_rows("a.bin", b"\x00\x01")["kind"] == "none"


def test_a_broken_spreadsheet_is_reported_not_raised() -> None:
    p = preview_rows("q.xlsx", b"not a zip")
    assert p["kind"] == "none" and "could not" in p["note"]


def test_percentiles_interpolate_and_handle_small_inputs() -> None:
    assert percentile([], 95) is None
    assert percentile([120], 95) == 120
    assert percentile([100, 200, 300, 400], 50) == 250
    assert percentile([100, 200, 300, 400], 95) == 385
