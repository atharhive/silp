# Contributing

- Python 3.12 managed with `uv`; frontend with `pnpm`.
- Run `make lint type test` before pushing. CI runs the same checks.
- Commits follow [Conventional Commits](https://www.conventionalcommits.org/). One logical change per commit; the body says why and references the requirement (`FR-xx`) and test (`T-xx`) IDs.
- Work on `feat/<milestone>-<topic>` branches and open a PR per milestone.
- Every feature ships with tests. Add a dependency only with a reason in the commit body.
- Record non-obvious decisions as a short ADR in `docs/adr/`.
- No hard-coded answers in runtime code. Sample data lives in `data/` and `tests/`, and every file in `data/` is listed in `data/SOURCES.md`.
