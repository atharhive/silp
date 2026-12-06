"""Fail if a README Mermaid diagram names a module path that does not exist (PRD 25.3).

Run: python scripts/check_diagrams.py   (also run by tests/unit/test_diagrams.py)
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = ["flowchart LR", "flowchart TB", "sequenceDiagram", "flowchart TD", "stateDiagram-v2"]
PATH = re.compile(r"\b((?:apps|packages|examples|deploy|docs)/[A-Za-z0-9_./-]+)")


def problems(readme: Path = ROOT / "README.md") -> list[str]:
    text = readme.read_text("utf-8")
    blocks = re.findall(r"```mermaid\n(.*?)```", text, re.S)
    out = []
    for kind in REQUIRED:
        if not any(b.lstrip().startswith(kind) for b in blocks):
            out.append(f"no {kind} diagram")
    for block in blocks:
        for raw in PATH.findall(block):
            path = raw.rstrip(".,")
            if not (ROOT / path).exists():
                out.append(f"diagram names {path}, which does not exist")
    return out


if __name__ == "__main__":
    found = problems()
    print("\n".join(found) or "diagrams ok")
    sys.exit(1 if found else 0)
