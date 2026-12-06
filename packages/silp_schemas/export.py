"""Export Pydantic models as JSON Schema files for other agents (run: make schemas)."""

import json
from pathlib import Path

from pydantic import BaseModel

from silp_schemas.envelope import Citation, Claim, Handoff, SilpEnvelope

MODELS: dict[str, type[BaseModel]] = {
    "silp_envelope": SilpEnvelope,
    "citation": Citation,
    "claim": Claim,
    "handoff": Handoff,
}


def render_schemas() -> dict[str, str]:
    """Return {filename: json text} for every exported model, with stable key order."""
    return {
        f"{name}.json": json.dumps(model.model_json_schema(), indent=2, sort_keys=True) + "\n"
        for name, model in MODELS.items()
    }


def write_schemas(out_dir: Path) -> None:
    """Write all schemas into `out_dir`, creating it if needed."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for filename, text in render_schemas().items():
        (out_dir / filename).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    write_schemas(Path(__file__).resolve().parents[2] / "schemas")
