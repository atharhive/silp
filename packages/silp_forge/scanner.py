"""Static safety scan of an invented skill, before any of it runs.

An invented skill is a pure function: it receives a dict and returns a dict. It has no business
with files, the network, processes or the interpreter's internals, so all of those are refused,
and so is any import outside a short allowlist. This is a gate, not the only defence: the code
that passes still runs in a sandbox.
"""

import ast
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ALLOWED_IMPORTS = frozenset(
    {
        "math",
        "json",
        "re",
        "decimal",
        "fractions",
        "statistics",
        "datetime",
        "typing",
        "collections",
        "itertools",
        "functools",
        "dataclasses",
        "enum",
        "string",
        "operator",
    }
)
TEST_IMPORTS = frozenset({"skill", "pytest"})
BANNED_CALLS = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "__import__",
        "open",
        "input",
        "breakpoint",
        "globals",
        "locals",
        "vars",
        "getattr",
        "setattr",
        "delattr",
        "memoryview",
        "exit",
        "quit",
    }
)
BANNED_ATTRS = frozenset(
    {"system", "popen", "spawn", "fork", "remove", "unlink", "rmdir", "write_text", "write_bytes"}
)
MAX_BYTES = 20_000


@dataclass(frozen=True)
class Finding:
    """One thing the scan objected to (or noted)."""

    severity: str  # "error" blocks the skill; "note" goes to the reviewer
    rule: str
    line: int
    message: str


def _scan_tree(tree: ast.AST, allowed: frozenset[str]) -> list[Finding]:
    out: list[Finding] = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] not in allowed:
                    out.append(
                        Finding("error", "import", line, f"import of {a.name!r} is not allowed")
                    )
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if node.level or mod not in allowed:
                out.append(
                    Finding("error", "import", line, f"import from {node.module!r} is not allowed")
                )
        elif isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name) and f.id in BANNED_CALLS:
                out.append(Finding("error", "call", line, f"{f.id}() is not allowed"))
            if isinstance(f, ast.Attribute) and f.attr in BANNED_ATTRS:
                out.append(Finding("error", "call", line, f".{f.attr}() is not allowed"))
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            out.append(Finding("error", "dunder", line, f"access to {node.attr} is not allowed"))
        elif isinstance(node, ast.Name) and node.id.startswith("__") and node.id != "__name__":
            out.append(Finding("error", "dunder", line, f"use of {node.id} is not allowed"))
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            out.append(Finding("error", "scope", line, "global and nonlocal are not allowed"))
    return out


def _lint(source: str) -> list[Finding]:
    """ruff on the skill, when it is installed. A missing ruff is reported, not hidden."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "skill.py"
        path.write_text(source, encoding="utf-8")
        try:
            done = subprocess.run(  # noqa: S603 - fixed argv, our own temp file
                [
                    sys.executable,
                    "-m",
                    "ruff",
                    "check",
                    "--no-cache",
                    "--select",
                    "E,F,B",
                    "--ignore",  # style, not safety: never worth refusing a working skill over
                    "F401,E501",
                    "--line-length",
                    "100",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return [Finding("note", "lint", 0, "ruff could not be run, so lint was skipped")]
    if "No module named ruff" in done.stderr:
        return [Finding("note", "lint", 0, "ruff is not installed, so lint was skipped")]
    if done.returncode != 0:
        first = (done.stdout.strip().splitlines() or ["lint failed"])[0]
        return [Finding("error", "lint", 0, first[:200])]
    return []


def scan(skill_py: str, test_py: str, *, lint: bool = True) -> list[Finding]:
    """Every finding for a skill and its tests. No `error` means it may go to the sandbox."""
    findings: list[Finding] = []
    for label, source, allowed in (
        ("skill.py", skill_py, ALLOWED_IMPORTS),
        ("test_skill.py", test_py, ALLOWED_IMPORTS | TEST_IMPORTS),
    ):
        if len(source.encode()) > MAX_BYTES:
            findings.append(
                Finding("error", "size", 0, f"{label} is larger than {MAX_BYTES} bytes")
            )
            continue
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            findings.append(Finding("error", "syntax", exc.lineno or 0, f"{label}: {exc.msg}"))
            continue
        findings += [
            Finding(f.severity, f.rule, f.line, f"{label}: {f.message}")
            for f in _scan_tree(tree, allowed)
        ]
        if label == "skill.py" and not any(
            isinstance(n, ast.FunctionDef) and n.name == "run" for n in ast.walk(tree)
        ):
            findings.append(Finding("error", "contract", 0, "skill.py must define run(data)"))
        if label == "test_skill.py":
            tests = [
                n
                for n in ast.walk(tree)
                if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
            ]
            if len(tests) < 3:
                findings.append(Finding("error", "tests", 0, "at least 3 tests are required"))
    if lint and not any(f.severity == "error" for f in findings):
        findings += _lint(skill_py)
    return findings
