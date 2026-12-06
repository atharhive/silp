"""Citation enforcement beyond schema shape: path resolution and evidence quality."""

import pytest

from envelope_factory import make_citation, make_envelope
from silp_core.errors import TrustError
from silp_core.trust import enforce_citations, find_citation_issues, resolve_path
from silp_schemas import Claim


def test_resolve_path_handles_keys_and_indexes() -> None:
    data = {"a": {"b": [10, {"c": 5}]}}
    assert resolve_path(data, "$.a.b[0]") == (True, 10)
    assert resolve_path(data, "$.a.b[1].c") == (True, 5)
    assert resolve_path(data, "$") == (True, data)


@pytest.mark.parametrize("path", ["a.b", "$.a.x", "$.a.b[9]", "$.a[0]", "$..a", "$.a b"])
def test_resolve_path_rejects_bad_or_missing_paths(path: str) -> None:
    assert resolve_path({"a": {"b": [1]}}, path)[0] is False


def test_valid_envelope_passes() -> None:
    env = make_envelope()
    assert enforce_citations(env) is env


def test_claim_path_must_exist_in_data() -> None:
    claim = Claim(id="c1", path="$.nope", text="t", citation_ids=["s1"])
    with pytest.raises(TrustError, match="not found in data"):
        enforce_citations(make_envelope(claims=[claim]))


def test_data_without_any_claims_is_rejected() -> None:
    assert "no claims cite it" in find_citation_issues(make_envelope(claims=[]))[0]


def test_error_envelope_with_no_claims_is_fine() -> None:
    assert find_citation_issues(make_envelope(status="error", data={}, claims=[])) == []


def test_url_citation_needs_url_and_snippet_not_blank() -> None:
    bad_url = make_citation("s1").model_copy(update={"kind": "url"})
    blank = make_citation("s2", snippet="  ")
    claim = Claim(id="c1", path="$.recommendation", text="t", citation_ids=["s1", "s2"])
    issues = find_citation_issues(make_envelope(claims=[claim], citations=[bad_url, blank]))
    assert any("requires a url" in i for i in issues)
    assert any("empty snippet" in i for i in issues)


def test_resolve_path_accepts_hyphenated_ids_and_quoted_keys() -> None:
    data = {"totals": {"sample-city-supply": 3.5, "a b": {"x.y": 7}}, "rows": [{"v-1": 1}]}
    assert resolve_path(data, "$.totals.sample-city-supply") == (True, 3.5)
    assert resolve_path(data, "$.rows[0].v-1") == (True, 1)
    assert resolve_path(data, "$.totals['a b']['x.y']") == (True, 7)
    assert resolve_path(data, "$.totals.missing-vendor") == (False, None)
    assert resolve_path(data, "$.totals['nope']") == (False, None)
    assert resolve_path(data, "$.totals.-bad") == (False, None)  # a key cannot start with a hyphen
