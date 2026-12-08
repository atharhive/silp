"""config/models.yaml loads, and bad configs are rejected."""

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from silp_adapters.llm import load_models_config

CONFIG = Path(__file__).resolve().parents[2] / "config/models.yaml"


def test_default_config_loads_with_expected_profiles() -> None:
    cfg = load_models_config(CONFIG)
    assert set(cfg.profiles) == {"cloud", "cloud-lite", "google", "free", "offline"}
    assert cfg.profiles["cloud"]["planner"].model == "anthropic/claude-sonnet-5.5"
    assert cfg.providers["ollama"].local and not cfg.providers["openrouter"].local


def _write(tmp_path: Path, mutate) -> Path:  # type: ignore[no-untyped-def]
    data = yaml.safe_load(CONFIG.read_text())
    mutate(data)
    path = tmp_path / "m.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


def test_offline_profile_cannot_use_a_remote_provider(tmp_path: Path) -> None:
    path = _write(
        tmp_path, lambda d: d["profiles"]["offline"]["planner"].update(provider="openrouter")
    )
    with pytest.raises(ValidationError, match="non-local"):
        load_models_config(path)


def test_unknown_provider_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, lambda d: d["profiles"]["cloud"]["forge"].update(provider="nope"))
    with pytest.raises(ValidationError, match="unknown provider"):
        load_models_config(path)


def test_budgets_must_be_positive(tmp_path: Path) -> None:
    path = _write(tmp_path, lambda d: d["budgets"].update(per_job_usd=0))
    with pytest.raises(ValidationError):
        load_models_config(path)
