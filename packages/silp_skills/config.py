"""Loads config/skills.yaml: confidence weights and scoring weights per skill."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from silp_core.procurement.leveling import Weights
from silp_core.trust import ConfidenceWeights


@dataclass(frozen=True)
class SkillsConfig:
    """Tuning for the built-in skills."""

    confidence: dict[str, ConfidenceWeights] = field(default_factory=dict)
    leveler_weights: Weights = field(default_factory=Weights)
    near_tie_margin: float = 0.02
    max_pages_per_query: int = 5

    def confidence_for(self, skill: str) -> ConfidenceWeights:
        """Weights for a skill, falling back to the default set."""
        return self.confidence.get(skill) or self.confidence.get("default") or ConfidenceWeights()


def load_skills_config(path: Path) -> SkillsConfig:
    """Read the YAML file; a missing file means defaults."""
    if not path.exists():
        return SkillsConfig()
    raw: dict[str, Any] = yaml.safe_load(path.read_text("utf-8")) or {}
    conf = {name: ConfidenceWeights(**w) for name, w in raw.get("confidence_weights", {}).items()}
    leveler = raw.get("bid_leveler", {})
    discovery = raw.get("vendor_discovery", {})
    return SkillsConfig(
        confidence=conf,
        leveler_weights=Weights(**leveler.get("weights", {})),
        near_tie_margin=float(leveler.get("near_tie_margin", 0.02)),
        max_pages_per_query=int(discovery.get("max_pages_per_query", 5)),
    )
