"""An invented skill on disk: SKILL.md (agentskills.io layout), skill.py, schemas and tests."""

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

NAME = re.compile(r"^[a-z][a-z0-9_]{2,40}$")
FILES = ("SKILL.md", "skill.py", "schema.in.json", "schema.out.json", "test_skill.py")


class ForgePackage(BaseModel):
    """What the author (a model, or a person) hands the Forge."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME.pattern)
    description: str = Field(min_length=10, max_length=300)
    when_to_use: str = Field(default="", max_length=600)
    skill_py: str
    test_py: str
    schema_in: dict[str, Any]
    schema_out: dict[str, Any]
    risk_notes: list[str] = Field(default_factory=list)

    def skill_md(self, version: str) -> str:
        """SKILL.md in the agentskills.io layout: frontmatter, then plain sections."""
        return (
            f"---\nname: {self.name}\ndescription: {self.description}\n"
            f'metadata:\n  version: "{version}"\n  origin: invented\n---\n\n'
            f"# {self.name}\n\n{self.description}\n\n## When to use\n\n"
            f"{self.when_to_use or self.description}\n\n## Input\n\nSee `schema.in.json`.\n\n"
            f"## Output\n\nSee `schema.out.json`. The result is returned as `data.result`.\n"
        )


def write_package(root: Path, pkg: ForgePackage, version: str = "1.0.0") -> Path:
    """Write the five files under root/<name>/<version>/ and return that directory."""
    target = root / pkg.name / version
    target.mkdir(parents=True, exist_ok=True)
    (target / "SKILL.md").write_text(pkg.skill_md(version), encoding="utf-8")
    (target / "skill.py").write_text(pkg.skill_py, encoding="utf-8")
    (target / "schema.in.json").write_text(json.dumps(pkg.schema_in, indent=2), encoding="utf-8")
    (target / "schema.out.json").write_text(json.dumps(pkg.schema_out, indent=2), encoding="utf-8")
    (target / "test_skill.py").write_text(pkg.test_py, encoding="utf-8")
    return target


def read_package(directory: Path) -> dict[str, str]:
    """The files of a package by name, for review in the gallery."""
    return {
        f: (directory / f).read_text(encoding="utf-8") for f in FILES if (directory / f).exists()
    }
