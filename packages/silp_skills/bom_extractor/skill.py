"""bom_extractor: deterministic parsing first; a model only structures rows the parser cannot read.

Rows the model structures are accepted only when two samples agree and the numbers and words
are really in the source row.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from silp_adapters.documents import ParsedDocument, Row, Section, parse_document
from silp_core.llm import CallContext, StructuredLLM
from silp_core.procurement.units import UnitError, canonical
from silp_core.skills import SkillContext
from silp_core.skills.ports import ArtifactPort
from silp_core.trust.grounding import name_in_sources, number_in_sources
from silp_prompts import render
from silp_schemas import Handoff, SilpEnvelope, Usage
from silp_skills.bom_extractor.parsing import (
    Parsed,
    categorize,
    find_columns,
    looks_like_item,
    parse_quantity,
    parse_table_row,
    parse_text_line,
)
from silp_skills.builder import EnvelopeBuilder, add_usage, breakdown
from silp_skills.config import SkillsConfig
from silp_skills.shapes import BomItem

CEMENT_BAG_KG = 50.0  # standard Indian cement bag


class BomInput(BaseModel):
    """Either an uploaded document or pasted text."""

    model_config = ConfigDict(extra="forbid")
    project_id: str
    document_id: str | None = None
    text: str | None = None

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if bool(self.document_id) == bool(self.text):
            raise ValueError("give exactly one of document_id or text")
        return self


class BomOutput(BaseModel):
    """Extracted lines, plus the rows that could not be read."""

    model_config = ConfigDict(extra="forbid")
    items: list[BomItem]
    unparsed_rows: list[str] = Field(default_factory=list)


class MessyItem(BaseModel):
    index: int
    description: str
    spec: str = ""
    quantity: str | float
    unit: str


class MessyRows(BaseModel):
    items: list[MessyItem]


@dataclass(frozen=True)
class _Found:
    section: Section
    row: Row
    parsed: Parsed
    by_model: bool = False


class BomExtractor:
    """Reads a BOQ into structured, cited line items."""

    name = "bom_extractor"
    version = "1.0.0"
    description = (
        "Extract bill-of-materials lines (item, spec, quantity, unit) from a BOQ file or text."
    )
    input_model = BomInput
    output_model = BomOutput
    irreversible = False
    approval_action: str | None = None
    allowed_tools: list[str] = []  # noqa: RUF012 - read-only

    def __init__(
        self,
        artifacts: ArtifactPort,
        llm: StructuredLLM | None = None,
        config: SkillsConfig | None = None,
    ) -> None:
        self._artifacts, self._llm, self._cfg = artifacts, llm, config or SkillsConfig()

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        assert isinstance(inp, BomInput)  # noqa: S101 - the executor validates input_model
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        doc_ref, doc = await self._load(inp)
        found, messy = self._parse(doc)
        warnings: list[str] = []
        usage, agree = Usage(), 1.0
        if messy and self._llm is not None:
            extra, usage, agree = await self._structure(ctx, messy)
            found.extend(extra)
        dropped = [r for _, r in messy if all(f.row is not r for f in found)]
        if dropped:
            warnings.append(f"{len(dropped)} rows could not be read and were left out")
        if not found:
            return b.build(
                data={"items": [], "unparsed_rows": [r.text for r in dropped]},
                breakdown=breakdown(0, 1, 1, 0),
                status="needs_human",
                handoff=Handoff(
                    question="I could not find any line items with a quantity and unit in this "
                    "document. Is it the right file, or can you paste the list as text?",
                    options=["Upload a different file", "Paste the items as text"],
                ),
                warnings=warnings,
                usage=usage,
            )
        items = self._items(b, doc_ref, found, warnings)
        deterministic = sum(1 for f in found if not f.by_model)
        candidates = len(found) + len(dropped)
        grounded = sum(1 for f in found if number_in_sources(f.parsed.quantity, [f.row.text]))
        data = {"items": items, "unparsed_rows": [r.text for r in dropped]}
        return b.build(
            data=data,
            breakdown=breakdown(
                len(found) / candidates, grounded / len(found), agree, deterministic / candidates
            ),
            weights=self._cfg.confidence_for(self.name),
            warnings=warnings,
            usage=usage,
        )

    # ---- loading and parsing --------------------------------------------------------------

    async def _load(self, inp: BomInput) -> tuple[str, ParsedDocument]:
        if inp.document_id:
            art = await self._artifacts.get(inp.document_id)
            return inp.document_id, parse_document(art.name, art.data)
        lines = [ln for ln in (inp.text or "").splitlines() if ln.strip()]
        rows = tuple(Row(f"line {i}", (ln.strip(),)) for i, ln in enumerate(lines, start=1))
        return "pasted-text", ParsedDocument("csv", (Section("text", rows),))

    @staticmethod
    def _parse(doc: ParsedDocument) -> tuple[list[_Found], list[tuple[Section, Row]]]:
        found: list[_Found] = []
        messy: list[tuple[Section, Row]] = []
        for section in doc.sections:
            rows = section.rows
            table = find_columns(rows)
            if table is not None:
                cols, header = table
                for row in rows[header + 1 :]:
                    parsed = parse_table_row(row, cols)
                    if parsed:
                        found.append(_Found(section, row, parsed))
                    elif looks_like_item(row):
                        messy.append((section, row))
                continue
            if not rows and section.text:  # a PDF page without a table
                rows = tuple(
                    Row(f"{section.name} line {i}", (ln.strip(),))
                    for i, ln in enumerate(section.text.splitlines(), start=1)
                    if ln.strip()
                )
            for row in rows:
                parsed = parse_text_line(row.text) if len(row.cells) == 1 else None
                if parsed:
                    found.append(_Found(section, row, parsed))
                elif looks_like_item(row):
                    messy.append((section, row))
        return found, messy

    # ---- model structuring ----------------------------------------------------------------

    async def _structure(
        self, ctx: SkillContext, messy: list[tuple[Section, Row]]
    ) -> tuple[list[_Found], Usage, float]:
        assert self._llm is not None  # noqa: S101
        rows = [{"index": i, "text": row.text} for i, (_, row) in enumerate(messy, start=1)]
        system = render("bom_structure", rows=rows)
        call = CallContext(trace_id=ctx.trace_id, job_id=ctx.job_id, task_id=ctx.task_id)
        messages = [{"role": "system", "content": system}]
        first = await self._llm.structured("extractor", messages, MessyRows, call)
        second = await self._llm.structured("extractor", messages, MessyRows, call)
        usage = add_usage(first.usage, second.usage)
        a = {i.index: i for i in first.value.items}
        c = {i.index: i for i in second.value.items}
        accepted: list[_Found] = []
        for index, (section, row) in enumerate(messy, start=1):
            parsed = _agreed(a.get(index), c.get(index))
            if parsed and _grounded(parsed, row):
                accepted.append(_Found(section, row, parsed, by_model=True))
        return accepted, usage, len(accepted) / len(messy)

    # ---- output ---------------------------------------------------------------------------

    @staticmethod
    def _items(
        b: EnvelopeBuilder, doc_ref: str, found: list[_Found], warnings: list[str]
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for n, f in enumerate(found, start=1):
            p = f.parsed
            category = categorize(p.description)
            bag_kg = CEMENT_BAG_KG if p.unit == "bag" and category == "cement" else None
            if p.unit == "bag" and bag_kg is None:
                warnings.append(f"L{n}: bag weight unknown; needed to compare prices per kg")
            ref = {"document_id": doc_ref, "section": f.section.name, "ref": f.row.ref}
            item = BomItem(
                line_id=f"L{n}", description=p.description, spec=p.spec, quantity=float(p.quantity),
                unit=p.unit, category=category, is_code=p.is_code, bag_kg=bag_kg, source_ref=ref,
            )  # fmt: skip
            items.append(item.model_dump(mode="json"))
            cite = b.cite("document", f"{doc_ref}/{f.section.name}/{f.row.ref}", f.row.text)
            b.claim(
                f"$.items[{n - 1}]", f"{p.description}: {p.quantity} {p.unit} ({f.row.ref})", [cite]
            )
        return items


def _agreed(a: MessyItem | None, c: MessyItem | None) -> Parsed | None:
    """Both samples must give the same quantity and unit."""
    if a is None or c is None:
        return None
    qa, qc = parse_quantity(str(a.quantity)), parse_quantity(str(c.quantity))
    try:
        ua, uc = canonical(a.unit), canonical(c.unit)
    except UnitError:
        return None
    if qa is None or qa != qc or ua != uc or not a.description.strip():
        return None
    return Parsed(a.description.strip(), Decimal(qa), ua, a.spec.strip(), False)


def _grounded(parsed: Parsed, row: Row) -> bool:
    """The quantity and the wording must actually be in the source row."""
    return number_in_sources(parsed.quantity, [row.text]) and name_in_sources(
        parsed.description, [row.text], threshold=0.85
    )
