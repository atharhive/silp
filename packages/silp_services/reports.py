"""Pure helpers for the web console: CSV export, file previews and percentiles."""

import csv
import io
import json
from typing import Any

import openpyxl

_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def _safe(value: object) -> str:
    """Text for a CSV cell. A leading =, +, - or @ would run as a formula in a spreadsheet."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA_STARTS) else text


def audit_csv(events: list[dict[str, Any]]) -> str:
    """The audit log as CSV, one event per row, payload as JSON."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["seq", "time", "type", "actor", "job_id", "task_id", "payload"])
    for e in events:
        writer.writerow(
            [
                e["seq"],
                _safe(e["ts"]),
                _safe(e["type"]),
                _safe(e["actor"]),
                _safe(e["job_id"]),
                _safe(e["task_id"]),
                _safe(json.dumps(e["payload"], ensure_ascii=False, sort_keys=True)),
            ]
        )
    return out.getvalue()


def preview_rows(
    filename: str, data: bytes, *, max_rows: int = 50, max_cols: int = 20
) -> dict[str, Any]:
    """The first rows of a CSV or XLSX for the Files page. PDFs are shown by the browser."""
    name = filename.lower()
    if name.endswith(".pdf"):
        return {"kind": "pdf"}
    rows: list[list[Any]]
    try:
        if name.endswith(".csv"):
            rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig", errors="replace"))))
        elif name.endswith(".xlsx"):
            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            sheet = wb.worksheets[0]
            rows = [list(r) for r in sheet.iter_rows(values_only=True)]
            wb.close()
        else:
            return {"kind": "none", "note": "no preview for this file type"}
    except Exception:  # any parser failure means "no preview", never a 500
        return {"kind": "none", "note": "could not read this file for a preview"}
    rows = [r for r in rows if any(c not in (None, "") for c in r)]
    if not rows:
        return {"kind": "table", "columns": [], "rows": [], "total_rows": 0, "truncated": False}
    header, body = rows[0][:max_cols], rows[1:]
    shown = [list(r[:max_cols]) for r in body[:max_rows]]
    return {
        "kind": "table",
        "columns": ["" if c is None else str(c) for c in header],
        "rows": shown,
        "total_rows": len(body),
        "truncated": len(body) > max_rows,
    }


def percentile(values: list[int] | list[float], p: float) -> float | None:
    """Linear-interpolated percentile of `values`, or None when there are none."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * p / 100
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return float(ordered[low] + (ordered[high] - ordered[low]) * (rank - low))
