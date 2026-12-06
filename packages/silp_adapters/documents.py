"""Deterministic document parsing (PRD 8.1): CSV, XLSX and PDF into sections of rows and text.

Every row remembers where it came from so a citation can point at it.
"""

import csv
import io
from dataclasses import dataclass, field
from typing import Literal

import openpyxl
import pdfplumber

from silp_core.errors import SilpError

Kind = Literal["csv", "xlsx", "pdf"]


class DocumentError(SilpError):
    """The file cannot be read as the format it claims to be."""


@dataclass(frozen=True)
class Row:
    """One table row with its source location (`ref` is e.g. 'sheet BOQ row 7')."""

    ref: str
    cells: tuple[str, ...]

    @property
    def text(self) -> str:
        """The row as one line, for use as a citation snippet."""
        return " | ".join(c for c in self.cells if c)


@dataclass(frozen=True)
class Section:
    """A sheet, a PDF page or a whole CSV."""

    name: str
    rows: tuple[Row, ...] = ()
    text: str = ""  # free text of the section (PDF pages)


@dataclass(frozen=True)
class ParsedDocument:
    """All sections of a document."""

    kind: Kind
    sections: tuple[Section, ...] = field(default_factory=tuple)

    @property
    def full_text(self) -> str:
        """Every row and paragraph as plain text, for grounding checks."""
        parts: list[str] = []
        for section in self.sections:
            parts.extend(r.text for r in section.rows)
            if section.text:
                parts.append(section.text)
        return "\n".join(parts)


def sniff(name: str) -> Kind:
    """File kind from its name."""
    lower = name.lower()
    if lower.endswith(".csv"):
        return "csv"
    if lower.endswith((".xlsx", ".xlsm")):
        return "xlsx"
    if lower.endswith(".pdf"):
        return "pdf"
    raise DocumentError(f"unsupported file type: {name!r} (use CSV, XLSX or PDF)")


def parse_document(name: str, data: bytes) -> ParsedDocument:
    """Parse by file extension."""
    kind = sniff(name)
    if kind == "csv":
        return parse_csv(data)
    return parse_xlsx(data) if kind == "xlsx" else parse_pdf(data)


def parse_csv(data: bytes) -> ParsedDocument:
    """A CSV is one section. A UTF-8 BOM and Windows line endings are handled."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DocumentError("CSV is not valid UTF-8") from exc
    rows = tuple(
        Row(f"row {i}", tuple(c.strip() for c in cells))
        for i, cells in enumerate(csv.reader(io.StringIO(text)), start=1)
        if any(c.strip() for c in cells)
    )
    return ParsedDocument("csv", (Section("csv", rows),))


def parse_xlsx(data: bytes) -> ParsedDocument:
    """Each worksheet is a section; cells are read as displayed values, empty rows skipped."""
    try:
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many types for corrupt files
        raise DocumentError(f"cannot read XLSX: {exc}") from exc
    sections: list[Section] = []
    for sheet in book.worksheets:
        rows = tuple(
            Row(f"sheet {sheet.title} row {i}", cells)
            for i, values in enumerate(sheet.iter_rows(values_only=True), start=1)
            if any(cells := tuple("" if v is None else _cell(v) for v in values))
        )
        sections.append(Section(sheet.title, rows))
    book.close()
    return ParsedDocument("xlsx", tuple(sections))


def _cell(value: object) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def parse_pdf(data: bytes) -> ParsedDocument:
    """Each page is a section with its text and any tables pdfplumber finds."""
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            sections = []
            for number, page in enumerate(pdf.pages, start=1):
                rows = tuple(
                    Row(f"page {number} row {i}", tuple((c or "").strip() for c in cells))
                    for table in page.extract_tables()
                    for i, cells in enumerate(table, start=1)
                    if any((c or "").strip() for c in cells)
                )
                sections.append(Section(f"page {number}", rows, page.extract_text() or ""))
    except Exception as exc:
        raise DocumentError(f"cannot read PDF: {exc}") from exc
    return ParsedDocument("pdf", tuple(sections))
