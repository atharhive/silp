"""Deterministic BOQ row parsing: header detection, quantity, unit, category."""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from silp_adapters.documents import Row
from silp_core.procurement.units import UnitError, canonical

_HEADERS: dict[str, tuple[str, ...]] = {
    "description": ("description", "item", "material", "particulars", "item description",
                    "name of item", "work item", "materials"),
    "quantity": ("qty", "quantity", "required qty", "qty required", "req qty"),
    "unit": ("unit", "uom", "units", "unit of measurement"),
    "spec": ("spec", "specification", "specifications", "grade", "size"),
    "code": ("s.no", "s no", "sl no", "sl.no", "sr no", "sr.no", "item no", "code", "dsr code"),
}  # fmt: skip

_CODE = re.compile(r"^(?:dsr\s*)?\d+(?:\.\d+)+$", re.IGNORECASE)
_NUMBER = re.compile(r"^\d[\d,]*(?:\.\d+)?$")
_TEXT_QTY_FIRST = re.compile(
    r"^\s*(?:\d+[.)]\s+)?(?P<qty>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>[A-Za-z][A-Za-z.]*)\s+(?:of\s+)?(?P<desc>.+?)\s*$"
)
_TEXT_QTY_LAST = re.compile(
    r"^\s*(?:\d+[.)]\s+)?(?P<desc>.+?)\s*[-:\u2013,]\s*(?P<qty>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>[A-Za-z][A-Za-z.]*)\s*$"
)

_CATEGORIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("cement", ("cement", "opc", "ppc")),
    ("steel", ("tmt", "rebar", "steel", "binding wire", "angle", "channel", "ms plate", "fe500")),
    ("aggregates", ("sand", "aggregate", "grit", "metal 20", "metal 10", "stone dust", "gravel")),
    ("masonry", ("brick", "aac", "block", "fly ash")),
    ("electrical", ("cable", "conduit", "mcb", "switch", "led", "panel", "wiring")),
    ("plumbing", ("cpvc", "upvc", "pvc", "valve", "pipe", "tap", "faucet", "sanitary")),
    ("finishing", ("paint", "primer", "putty", "tile", "plaster", "waterproof")),
    ("timber", ("plywood", "shuttering", "timber", "door", "frame", "teak")),
)  # fmt: skip


@dataclass(frozen=True)
class Columns:
    """Where each field lives in a table, as column indexes."""

    description: int
    quantity: int
    unit: int | None = None
    spec: int | None = None
    code: int | None = None


@dataclass(frozen=True)
class Parsed:
    """A row read without a model."""

    description: str
    quantity: Decimal
    unit: str  # canonical
    spec: str
    is_code: bool


def parse_quantity(text: str) -> Decimal | None:
    """'1,200.50' -> Decimal; anything that is not a plain positive number -> None."""
    cleaned = text.replace("₹", "").strip()
    if not _NUMBER.match(cleaned):
        return None
    try:
        value = Decimal(cleaned.replace(",", ""))
    except InvalidOperation:
        return None
    return value if value > 0 else None


def categorize(description: str) -> str:
    """First matching category keyword wins; 'other' when none do."""
    text = description.lower()
    for category, words in _CATEGORIES:
        if any(re.search(rf"\b{re.escape(w)}", text) for w in words):
            return category
    return "other"


def find_columns(rows: tuple[Row, ...]) -> tuple[Columns, int] | None:
    """Find the header row (first row naming a description and a quantity column).

    Returns the column map and the index in `rows` of the header, or None if no table is found.
    """
    for pos, row in enumerate(rows[:15]):
        found: dict[str, int] = {}
        for col, cell in enumerate(row.cells):
            label = " ".join(cell.lower().replace("_", " ").split())
            for field_name, names in _HEADERS.items():
                if label in names and field_name not in found:
                    found[field_name] = col
        if "description" in found and "quantity" in found:
            return Columns(
                found["description"], found["quantity"], found.get("unit"), found.get("spec"),
                found.get("code"),
            ), pos  # fmt: skip
    return None


def parse_table_row(row: Row, cols: Columns) -> Parsed | None:
    """A table row the fixed parser can read completely, else None (a messy row)."""
    cells = row.cells
    desc = cells[cols.description].strip() if cols.description < len(cells) else ""
    qty = parse_quantity(cells[cols.quantity]) if cols.quantity < len(cells) else None
    unit_text = cells[cols.unit].strip() if cols.unit is not None and cols.unit < len(cells) else ""
    if not desc or qty is None:
        return None
    # Unit may sit in its own column or be glued to the quantity ("40 MT") in a quantity cell.
    if not unit_text:
        return None
    try:
        unit = canonical(unit_text)
    except UnitError:
        return None
    spec = cells[cols.spec].strip() if cols.spec is not None and cols.spec < len(cells) else ""
    code_cell = cells[cols.code].strip() if cols.code is not None and cols.code < len(cells) else ""
    return Parsed(desc, qty, unit, spec, bool(_CODE.match(code_cell)))


def parse_text_line(line: str) -> Parsed | None:
    """'40 MT TMT bars 12mm' or 'OPC cement - 200 bags' -> Parsed, else None."""
    for pattern in (_TEXT_QTY_FIRST, _TEXT_QTY_LAST):
        m = pattern.match(line)
        if not m:
            continue
        qty = parse_quantity(m["qty"])
        try:
            unit = canonical(m["unit"])
        except UnitError:
            continue
        if qty is not None:
            return Parsed(m["desc"].strip(" ,;"), qty, unit, "", False)
    return None


def looks_like_item(row: Row) -> bool:
    """A row worth sending to the model: has words and at least one number."""
    text = row.text
    return bool(re.search(r"[A-Za-z]{3,}", text)) and bool(re.search(r"\d", text))
