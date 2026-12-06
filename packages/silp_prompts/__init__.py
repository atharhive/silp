"""Versioned prompt templates (Jinja2). Render with `render(name, **vars)`; undefined vars raise."""

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

_ENV = Environment(
    loader=FileSystemLoader(Path(__file__).parent),
    undefined=StrictUndefined,
    autoescape=False,  # noqa: S701 - these are LLM prompts, not HTML
    keep_trailing_newline=True,
    trim_blocks=True,
    lstrip_blocks=True,
)


def render(name: str, **variables: Any) -> str:
    """Render the template `<name>.jinja`."""
    return _ENV.get_template(f"{name}.jinja").render(**variables)
