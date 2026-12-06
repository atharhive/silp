"""Model routing config (config/models.yaml): providers, per-role models per profile, budgets."""

from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

RoleName = Literal["planner", "extractor", "forge"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Provider(_Strict):
    """An OpenAI-compatible endpoint."""

    base_url: str
    api_key_env: str | None = None
    local: bool = False
    reports_cost: bool = False


class ModelRef(_Strict):
    """Which provider and model serve a role."""

    provider: str
    model: str


class Budgets(_Strict):
    """Spending caps in USD."""

    per_task_usd: float = Field(gt=0)
    per_job_usd: float = Field(gt=0)


class ModelsConfig(_Strict):
    """The whole models.yaml."""

    fx_inr_per_usd: float = Field(gt=0)
    providers: dict[str, Provider]
    profiles: dict[str, dict[RoleName, ModelRef]]
    budgets: Budgets

    @model_validator(mode="after")
    def _check_references(self) -> Self:
        for profile, roles in self.profiles.items():
            for role, ref in roles.items():
                if ref.provider not in self.providers:
                    raise ValueError(f"{profile}.{role}: unknown provider {ref.provider!r}")
        offline = self.profiles.get("offline", {})
        remote = [r for r, ref in offline.items() if not self.providers[ref.provider].local]
        if remote:
            raise ValueError(f"offline profile uses non-local providers for: {remote}")
        return self


def load_models_config(path: Path) -> ModelsConfig:
    """Load and validate config/models.yaml."""
    return ModelsConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
