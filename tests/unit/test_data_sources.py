"""T-DATA-01: every file under data/ is in data/SOURCES.md; sample vendors are fictional."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"


def test_every_data_file_is_listed_in_sources() -> None:  # T-DATA-01
    sources = (DATA / "SOURCES.md").read_text("utf-8")
    files = [p for p in DATA.rglob("*") if p.is_file() and p.name != "SOURCES.md"]
    assert files, "expected sample data"
    folders = ("data/eval/",)  # generated sets are listed once as a folder
    missing = sorted(
        str(p.relative_to(ROOT))
        for p in files
        if str(p.relative_to(ROOT)) not in sources
        and not str(p.relative_to(ROOT)).startswith(folders)
    )
    assert all(f in sources for f in folders)
    assert missing == [], f"not listed in data/SOURCES.md: {missing}"


def test_sample_vendors_are_clearly_fictional() -> None:
    raw = yaml.safe_load((DATA / "samples/vendors/registry.yaml").read_text("utf-8"))
    for vendor in raw["vendors"]:
        assert vendor["name"].startswith("Sample — "), vendor["name"]
        assert vendor["email"].endswith(".example"), vendor["email"]  # RFC 2606: cannot be real
        assert vendor["website"].endswith(".example") or ".example" in vendor["website"]
