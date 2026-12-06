# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- Repository tooling: uv project, ruff, mypy, pytest, pre-commit, CI (M0).
- `SilpEnvelope` schemas with JSON Schema export, and the trust layer: citation enforcement, grounding checks, confidence scoring (M1).
- Clock abstraction with `SimClock`, SQLAlchemy models and migrations, append-only event store with projections, checkpoints and rebuild (M2).
- YAML policy engine with RBAC and ordered, limit-aware approvals; executor with leases, retries and backoff; scheduler; idempotent mail adapter; approval service with escalation; `kill -9` resume test (M3).
- Model router (OpenRouter and Ollama over httpx) with per-call usage and cost tracking, budgets, structured-output repair and an offline socket guard; planner with validated task DAGs, a repair loop, plan review and replanning after failures (M4).
- Twelve built-in skills (BOM extraction, vendor discovery, RFQ draft/send/quote parsing, bid levelling, lead-time risk, PO draft/issue/delivery/delay checks, status Q&A), deterministic unit and landed-cost maths, document parsing, search providers, fictional sample data and an end-to-end procurement job test (M5).
- REST API under `/api/v1` with API-key auth, RFC 7807 errors, rate limiting, server-sent events, uploads and an admin surface; MCP server (stdio and HTTP) with the eleven PRD tools and resources; Telegram bot with account linking, requests, approvals by button and proactive notifications; a mock Amber client; the worker, a shared runtime and admin CLI; security tests for auth, project isolation, webhook secret and prompt injection (M6).

- Command Center web app at `/app/` (M7): sign-in with an API key, overview with live activity, jobs with a live plan graph, filterable timeline and a "now" panel, approvals inbox with evidence, bid comparison with XLSX download, files with CSV/XLSX/PDF previews, audit log with CSV export, team and roles with an editable approval-limits policy, costs and performance, and a time machine in simulation mode. Light and dark themes, a token-enforced design system, per-page unslop audits, Playwright flows with visual baselines, and a Lighthouse accessibility score of 100 on every page.
- Console endpoints (`/overview`, `/audit`, `/documents`, bids, `/admin/users`, `/admin/policies`, `/clock`), cross-process policy edits through a hot-reloaded override file, `python -m silp_services seed-demo`, and static serving of the web build via `SILP_WEB_DIR`.

- Skill Forge (M8): invented skills in the agentskills.io layout (`SKILL.md`, `skill.py`, schemas, tests), written by a model or submitted by hand, refused by an AST allowlist scan and ruff before anything runs, tested and executed in a Docker sandbox (a labelled reduced fallback without Docker), queued for an admin, then registered and run through the same trust layer. REST `/inventions`, an Inventions page, a reference `bar_bending_weights` skill, ADR 0006.
- Evals (M9): `make eval` over generated dev and held-out sets (15 cases each) for BOQ parsing, bid levelling and lead-time risk, with reports in `evals/reports`. README with five Mermaid diagrams and a check that every path they name exists, banner, screenshots, demo script, VPS deploy script with Caddy and systemd files, 10-slide pitch deck (PDF).

### Fixed
- Claim paths with hyphenated ids (such as vendor ids) are now resolved by the trust layer.
- Approvers are checked against the amount recorded on the approval, not planner-written task input.
- A job whose model cannot be reached now moves to `needs_human` with a clear message instead of crashing and staying in `created`.
- Approvals check who may decide before the approval's state, so a caller who may never approve cannot learn which approvals are pending.
- A project a site engineer is not on answers `404` instead of `403`, so it cannot be told apart from a project that does not exist.
