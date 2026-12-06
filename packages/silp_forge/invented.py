"""An approved invented skill, as the executor sees it. It runs in the sandbox every time."""

import json
from pathlib import Path
from typing import Any

import jsonschema
from pydantic import BaseModel, ConfigDict

from silp_core.errors import SilpError
from silp_core.skills import SkillContext
from silp_forge.sandbox import Sandbox
from silp_schemas import SilpEnvelope
from silp_skills.builder import EnvelopeBuilder, breakdown


class _Free(BaseModel):
    model_config = ConfigDict(extra="allow")


class InventedSkill:
    """Validates input against schema.in.json, runs skill.py in the sandbox, checks the output
    against schema.out.json and returns it in a cited envelope. It never touches anything else."""

    irreversible = False
    approval_action: str | None = None
    allowed_tools: list[str] = []  # noqa: RUF012
    input_model = _Free
    output_model = _Free

    def __init__(
        self, name: str, version: str, description: str, directory: Path, sandbox: Sandbox
    ) -> None:
        self.name, self.version, self.description = name, version, description
        self._dir, self._sandbox = directory, sandbox
        self._schema_in: dict[str, Any] = json.loads((directory / "schema.in.json").read_text())
        self._schema_out: dict[str, Any] = json.loads((directory / "schema.out.json").read_text())

    async def run(self, ctx: SkillContext, inp: BaseModel) -> SilpEnvelope:
        data = inp.model_dump()
        b = EnvelopeBuilder(self.name, self.version, ctx.trace_id, ctx.clock.now())
        try:
            jsonschema.validate(data, self._schema_in)
        except jsonschema.ValidationError as exc:
            raise SilpError(
                f"{self.name}: input does not match the skill's schema: {exc.message}"
            ) from exc
        done = await self._sandbox.run("call", self._dir, json.dumps(data).encode())
        if not done.ok or done.output is None:
            raise SilpError(f"{self.name} failed in the sandbox: {done.detail or 'no output'}")
        result = done.output["result"]
        try:
            jsonschema.validate(result, self._schema_out)
        except jsonschema.ValidationError as exc:
            raise SilpError(
                f"{self.name}: output does not match the skill's schema: {exc.message}"
            ) from exc
        cite = b.cite(
            "calculation",
            f"invented/{self.name}/{self.version}",
            f"{self.name} {self.version} ran in a {done.level} sandbox in {done.duration_ms} ms",
        )
        b.claim("$.result", f"{self.name} computed this result from the input", [cite])
        warnings = [
            "Written by Silp and approved by an admin; check the result before relying on it."
        ]
        if done.level == "reduced":
            warnings.append("Ran in the reduced sandbox (no container).")
        return b.build(
            data={"result": result}, breakdown=breakdown(1.0, 1.0, 0.7, 1.0), warnings=warnings
        )
