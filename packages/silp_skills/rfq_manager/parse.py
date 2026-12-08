"""parse_quote: a vendor's reply (XLSX, CSV, PDF table or pasted rows) into a structured quote."""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, model_validator
from rapidfuzz import fuzz

from silp_adapters.documents import ParsedDocument, Row, parse_csv, parse_document
from silp_core.procurement.units import UnitError, canonical
from silp_core.skills import SkillContext
from silp_core.skills.ports import ArtifactPort
from silp_core.trust.grounding import number_in_sources
from silp_schemas import Handoff, SilpEnvelope
from silp_skills.bom_extractor.parsing import parse_quantity
from silp_skills.builder import EnvelopeBuilder, breakdown
from silp_skills.config import SkillsConfig
from silp_skills.shapes import BomItem, Quote, QuoteItem

_HEADERS: dict[str, tuple[str, ...]] = {
    "line": ("line", "line id", "line no", "ref", "s.no", "sl no", "sr no", "item no"),
    "description": ("item", "description", "item description", "material", "particulars"),
    "price": ("unit price", "rate", "price", "unit rate", "rate (₹)", "rate (inr)", "price (₹)"),
    "unit": ("unit", "uom", "per", "price unit", "rate per"),
    "gst": ("gst", "gst %", "gst%", "tax", "gst (%)"),
    "freight": ("freight", "transport", "freight (₹)", "freight (inr)"),
    "lead": ("lead time", "lead time (days)", "delivery days", "delivery", "days", "lead days"),
}  # fmt: skip
_VALID = re.compile(
    r"valid(?:ity)?(?:\s+(?:till|until|up\s*to|through|:))?\s*:?\s*"
    r"(\d{1,2}[-/ ][A-Za-z0-9]{1,3}[-/ ]\d{4}|\d{4}-\d{2}-\d{2})",
    re.I,
)
_EXCLUDES = re.compile(r"(?:exclusions?|excludes?|not included)\s*:?\s*(.+)", re.I)
_LEAD = re.compile(r"(?:lead\s*time|delivery(?:\s+within)?)\s*:?\s*(\d{1,3})\s*days?", re.I)
_PRICE_PER = re.compile(r"^(?P<price>[\d,]+(?:\.\d+)?)\s*/\s*(?P<unit>[A-Za-z.]+)$")
_DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%d %b %Y", "%d-%b-%Y", "%d %B %Y", "%Y-%m-%d")
MATCH_THRESHOLD = 85


class ParseQuoteInput(BaseModel):
    """Whose quote it is, and the reply as a file or pasted rows."""

    model_config = ConfigDict(extra="forbid")
    vendor_id: str
    vendor_name: str
    document_id: str | None = None
    text: str | None = None

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if bool(self.document_id) == bool(self.text):
            raise ValueError("give exactly one of document_id or text")
        return self


class ParseQuoteOutput(BaseModel):
    """The parsed quote, plus rows that matched no BOQ line."""

    model_config = ConfigDict(extra="forbid")
    quote: dict[str, Any]
    unmatched_rows: list[str] = []


def _date(text: str) -> date | None:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    return None


def _columns(row: Row) -> dict[str, int] | None:
    found: dict[str, int] = {}
    for col, cell in enumerate(row.cells):
        label = " ".join(cell.lower().split())
        for key, names in _HEADERS.items():
            if label in names and key not in found:
                found[key] = col
    return found if "price" in found and ("description" in found or "line" in found) else None


class ParseQuote:
    """Deterministic: rows are matched to BOQ lines by line id or by close description."""

    name = "parse_quote"
    needs = ("bom_extractor",)  # skills whose results it reads; the planner wires them in
    version = "1.0.0"
    description = (
        "Parse a vendor's quote file into unit prices, GST, freight and lead times per line."
    )
    input_model = ParseQuoteInput
    output_model = ParseQuoteOutput
    irreversible = False
    approval_action: str | None = None
    allowed_tools: list[str] = []  # noqa: RUF012 - read-only

    def __init__(self, artifacts: ArtifactPort, config: SkillsConfig | None = None) -> None:
        self._artifacts = artifacts
        self._cfg = config or SkillsConfig()

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        assert isinstance(inp, ParseQuoteInput)  # noqa: S101 - validated by the executor
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        doc_ref, doc = await self._load(inp)
        boms = [
            BomItem.model_validate(i)
            for e in ctx.upstream_from("bom_extractor")
            for i in e.data["items"]
        ]
        items: list[QuoteItem] = []
        unmatched: list[str] = []
        sources: list[tuple[Row, str]] = []
        all_text: list[str] = []
        warnings: list[str] = []
        doc_lead: int | None = None
        validity: date | None = None
        exclusions: list[str] = []
        candidate_rows = 0
        for section in doc.sections:
            cols, header = None, -1
            for pos, row in enumerate(section.rows[:15]):
                cols = _columns(row)
                if cols:
                    header = pos
                    break
            for pos, row in enumerate(section.rows):
                text = row.text
                all_text.append(text)
                if m := _VALID.search(text):
                    validity = validity or _date(m.group(1))
                if m := _EXCLUDES.search(text):
                    exclusions += [e.strip() for e in re.split(r"[;,]", m.group(1)) if e.strip()]
                if m := _LEAD.search(text):
                    doc_lead = doc_lead or int(m.group(1))
                if cols is None or pos <= header:
                    continue
                candidate_rows += 1
                parsed = self._row(row, cols, boms)
                if parsed is None:
                    unmatched.append(text)
                else:
                    items.append(parsed)
                    sources.append((row, f"{doc_ref}/{section.name}/{row.ref}"))
        if doc_lead is not None:
            items = [
                i if i.lead_time_days else i.model_copy(update={"lead_time_days": doc_lead})
                for i in items
            ]
        if not items:
            empty = {"vendor_id": inp.vendor_id, "vendor_name": inp.vendor_name, "items": []}
            return b.build(
                data={"quote": empty, "unmatched_rows": unmatched},
                breakdown=breakdown(0, 1, 1, 0),
                status="needs_human",
                handoff=Handoff(
                    question=f"I could not read any priced lines from {inp.vendor_name}'s quote. "
                    "Can you check the file or enter the prices?",
                    options=["Upload a clearer file", "I will enter prices manually"],
                ),
            )
        quote = Quote(
            vendor_id=inp.vendor_id, vendor_name=inp.vendor_name, items=items,
            validity_date=validity, exclusions=exclusions,
            source_ref={"document_id": doc_ref},
        )  # fmt: skip
        for n, (row, ref) in enumerate(sources):
            cite = b.cite("document", ref, row.text)
            b.claim(
                f"$.quote.items[{n}]", f"{inp.vendor_name} quoted line {items[n].line_id}", [cite]
            )
            price_ok = number_in_sources(Decimal(str(items[n].unit_price)), [row.text])
            if not price_ok:
                warnings.append(f"{items[n].line_id}: price not found verbatim in the row")
        if unmatched:
            warnings.append(f"{len(unmatched)} rows did not match any BOQ line")
        if validity is not None and validity < ctx.clock.now().date():
            warnings.append(f"quote expired on {validity.isoformat()}")
        wanted = {i.line_id for i in boms}
        coverage = len({i.line_id for i in items} & wanted) / len(wanted) if wanted else 1.0
        grounded = sum(
            number_in_sources(Decimal(str(i.unit_price)), [r.text])
            for (r, _), i in zip(sources, items, strict=True)
        )
        return b.build(
            data={"quote": quote.model_dump(mode="json"), "unmatched_rows": unmatched},
            breakdown=breakdown(
                coverage, grounded / len(items), 1.0, len(items) / max(1, candidate_rows)
            ),
            weights=self._cfg.confidence_for(self.name),
            warnings=warnings,
        )

    async def _load(self, inp: ParseQuoteInput) -> tuple[str, ParsedDocument]:
        if inp.document_id:
            art = await self._artifacts.get(inp.document_id)
            return inp.document_id, parse_document(art.name, art.data)
        return "pasted-text", parse_csv((inp.text or "").encode())

    @staticmethod
    def _row(row: Row, cols: dict[str, int], boms: list[BomItem]) -> QuoteItem | None:
        def cell(key: str) -> str:
            i = cols.get(key)
            return row.cells[i].strip() if i is not None and i < len(row.cells) else ""

        price_text, unit_text = cell("price").replace("₹", "").strip(), cell("unit")
        if m := _PRICE_PER.match(price_text):  # "58,400/MT"
            price_text, unit_text = m["price"], unit_text or m["unit"]
        price = parse_quantity(price_text)
        if price is None or not unit_text:
            return None
        try:
            unit = canonical(unit_text)
        except UnitError:
            return None
        line_id = _match_line(cell("line"), cell("description"), boms)
        if line_id is None:
            return None
        gst = parse_quantity(cell("gst").replace("%", "")) if cell("gst") else None
        freight = parse_quantity(cell("freight").replace("₹", "")) if cell("freight") else None
        lead = parse_quantity(re.sub(r"[^\d.]", "", cell("lead"))) if cell("lead") else None
        return QuoteItem(
            line_id=line_id, unit_price=float(price), unit=unit,
            gst_pct=float(gst) if gst is not None else 18.0,
            freight=float(freight) if freight is not None else 0.0,
            lead_time_days=int(lead) if lead is not None else 0,
        )  # fmt: skip


def _match_line(line_cell: str, description: str, boms: list[BomItem]) -> str | None:
    """By line id when given and known, otherwise by close description to exactly one BOQ line."""
    if line_cell and any(b.line_id == line_cell for b in boms):
        return line_cell
    if not boms:
        return line_cell or None
    scored = sorted(
        (
            (fuzz.token_set_ratio(description.lower(), b.description.lower()), b.line_id)
            for b in boms
        ),
        reverse=True,
    )
    if not scored or scored[0][0] < MATCH_THRESHOLD:
        return None
    if len(scored) > 1 and scored[1][0] >= scored[0][0] - 3:
        return None  # two lines look equally close: do not guess
    return scored[0][1]
