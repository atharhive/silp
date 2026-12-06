"""Generate the sample vendor quotes in data/samples/quotes/ (PRD 16).

Everything here is fictional: the vendors are the "Sample -" vendors from
data/samples/vendors/registry.yaml and the prices are invented round numbers, not market data.
Run `uv run python scripts/make_sample_quotes.py` to regenerate; the output is deterministic.
"""

from pathlib import Path

import openpyxl
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

OUT = Path(__file__).resolve().parents[1] / "data" / "samples" / "quotes"
HEADER = ["Item", "Rate", "Unit", "GST %", "Freight", "Lead time (days)"]

# vendor file -> (title, validity, exclusions, rows). Rows are in BOQ order; a vendor that
# does not stock an item simply leaves it out, which the bid leveler reports as a scope gap.
QUOTES = {
    "acme_steel.xlsx": (
        "Quotation - Sample — Acme Steel Traders",
        "Valid till 31-Dec-2026",
        "Excludes: unloading, insurance",
        [
            ["TMT bars Fe500D 12mm", 58400, "MT", 18, 12000, 10],
            ["OPC 53 grade cement", 392, "bag", 28, 4000, 7],
            ["Binding wire 18 gauge", 78, "kg", 18, 0, 10],
        ],
    ),
    "budget_bars.pdf": (
        "Quotation - Sample — Budget Bars Co",
        "Valid till 20-Dec-2026",
        "Excludes: transport beyond Pimpri-Chinchwad",
        [
            ["TMT bars Fe500D 12mm", 56900, "MT", 18, 15000, 14],
            ["Binding wire 18 gauge", 74, "kg", 18, 0, 14],
        ],
    ),
    "city_supply.xlsx": (
        "Quotation - Sample — City Building Supply",
        "Valid till 31-Dec-2026",
        "Excludes: unloading",
        [
            ["TMT bars Fe500D 12mm", 59200, "MT", 18, 0, 4],
            ["OPC 53 grade cement", 386, "bag", 28, 0, 3],
            ["Binding wire 18 gauge", 81, "kg", 18, 0, 4],
            ["River sand Zone II", 3100, "cum", 5, 6000, 5],
        ],
    ),
}


def write_xlsx(path: Path, title: str, validity: str, exclusions: str, rows: list[list]) -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Quote"
    for line in ([title], [validity], [exclusions], HEADER, *rows):
        sheet.append(line)
    book.save(path)


def write_pdf(path: Path, title: str, validity: str, exclusions: str, rows: list[list]) -> None:
    pad = [""] * (len(HEADER) - 1)
    table = Table([[title, *pad], [validity, *pad], [exclusions, *pad], HEADER, *rows])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, "black")]))
    SimpleDocTemplate(str(path), pagesize=A4).build([table])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (title, validity, exclusions, rows) in QUOTES.items():
        writer = write_pdf if name.endswith(".pdf") else write_xlsx
        writer(OUT / name, title, validity, exclusions, rows)
        print("wrote", OUT / name)


if __name__ == "__main__":
    main()
