# ADR 0006: Sandbox for invented skills

Status: accepted. Applies to PRD section 15.

## Decision

An invented skill is a pure function (`run(data) -> dict`). It is checked in three layers, and the
first two do not trust the third:

1. **Static scan** (`silp_forge.scanner`): AST allowlist of imports, no `eval`/`exec`/`open`/
   `getattr`/dunder access, size limit, at least three tests, and ruff. Failing code never runs.
2. **Sandbox** (`silp_forge.sandbox`): tests run, and later every call runs, in a Docker container
   with no network, a read-only root, 512 MB, 1 CPU, 64 processes, a non-root user, all capabilities
   dropped and a timeout. Output is validated against `schema.out.json` and wrapped in a cited
   envelope, so it passes the same trust layer as every other skill.
3. **Human approval**: only an admin can activate a skill, and only one whose checks passed.

## Fallback

Without Docker (or without the `python:3.12-alpine` image) the sandbox is a child process with CPU,
memory and file-size limits and an empty environment. It has **no network isolation**. Every
result records `sandbox_level`, the Inventions page shows it, and the run's envelope carries a
warning when it was `reduced`.

## Consequences

- Invented skills cannot shadow a built-in skill name.
- Skills are limited to computation. A skill that needs files or the network is out of scope.
- A skill's tests run in the same sandbox as the skill. mypy is not run on invented code.
