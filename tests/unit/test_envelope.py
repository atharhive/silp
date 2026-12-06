"""Envelope integrity rules: T-CITE-01, T-CITE-02, handoff rule (PRD 10.2), T-SCHEMA-02."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from envelope_factory import make_citation, make_envelope
from silp_schemas import Claim, Handoff
from silp_schemas.export import render_schemas

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "schemas"


def test_valid_envelope_roundtrips_through_json() -> None:
    env = make_envelope()
    assert type(env).model_validate_json(env.model_dump_json()) == env


def test_claim_without_citations_is_rejected() -> None:  # T-CITE-01
    with pytest.raises(ValidationError):
        Claim(id="c1", path="$.x", text="t", citation_ids=[])


def test_claim_citing_unknown_id_is_rejected() -> None:  # T-CITE-02
    bad = Claim(id="c1", path="$.x", text="t", citation_ids=["s99"])
    with pytest.raises(ValidationError, match="unknown citation ids"):
        make_envelope(claims=[bad])


def test_duplicate_citation_ids_are_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate citation ids"):
        make_envelope(citations=[make_citation("s1"), make_citation("s1")])


def test_needs_human_requires_handoff() -> None:
    with pytest.raises(ValidationError, match="requires a handoff"):
        make_envelope(status="needs_human")
    env = make_envelope(status="needs_human", handoff=Handoff(question="Which?", options=["a"]))
    assert env.handoff is not None


def test_handoff_needs_options() -> None:
    with pytest.raises(ValidationError):
        Handoff(question="Which?", options=[])


def test_confidence_must_be_between_zero_and_one() -> None:
    with pytest.raises(ValidationError):
        make_envelope(confidence=1.2)


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        make_envelope(surprise=1)


def test_exported_json_schemas_match_committed_files() -> None:  # T-SCHEMA-02
    rendered = render_schemas()
    assert rendered, "no schemas rendered"
    for filename, text in rendered.items():
        committed = (SCHEMA_DIR / filename).read_text(encoding="utf-8")
        assert json.loads(committed) == json.loads(text), f"{filename} is stale; run: make schemas"
