"""The README's architecture diagrams only name things that exist (PRD 25.3)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from check_diagrams import problems


def test_the_readme_has_all_five_diagrams_and_every_path_exists() -> None:
    assert problems() == []
