"""Citation enforcement: every claim must point at real data and real evidence (FR-31)."""

import re
from typing import Any

from silp_core.errors import TrustError
from silp_schemas import SilpEnvelope

_TOKEN = re.compile(r"\.([A-Za-z_][\w-]*)|\[(\d+)\]|\['([^']+)'\]")


def resolve_path(data: Any, path: str) -> tuple[bool, Any]:
    """Resolve a simple JSONPath ($, .key, [n], ['any key']) in `data`. Returns (found, value)."""
    if not path.startswith("$"):
        return False, None
    rest = path[1:]
    current = data
    pos = 0
    while pos < len(rest):
        match = _TOKEN.match(rest, pos)
        if match is None:
            return False, None
        dotted, index, quoted = match.groups()
        key = dotted if dotted is not None else quoted
        if key is not None:
            if not isinstance(current, dict) or key not in current:
                return False, None
            current = current[key]
        else:
            i = int(index)
            if not isinstance(current, list) or i >= len(current):
                return False, None
            current = current[i]
        pos = match.end()
    return True, current


def find_citation_issues(env: SilpEnvelope) -> list[str]:
    """List every way `env` breaks the citation rules; empty means it passes."""
    issues: list[str] = []
    if env.status in ("ok", "partial") and env.data and not env.claims:
        issues.append("data is present but no claims cite it")
    for claim in env.claims:
        found, _ = resolve_path(env.data, claim.path)
        if not found:
            issues.append(f"claim {claim.id}: path {claim.path} not found in data")
    for cit in env.citations:
        if cit.kind == "url" and not cit.url:
            issues.append(f"citation {cit.id}: kind url requires a url")
        if not cit.snippet.strip():
            issues.append(f"citation {cit.id}: empty snippet")
    return issues


def enforce_citations(env: SilpEnvelope) -> SilpEnvelope:
    """Return `env` unchanged if it passes, otherwise raise TrustError listing every issue."""
    issues = find_citation_issues(env)
    if issues:
        raise TrustError(issues)
    return env
