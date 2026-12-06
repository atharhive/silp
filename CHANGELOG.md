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

### Fixed
- Claim paths with hyphenated ids (such as vendor ids) are now resolved by the trust layer.
- Approvers are checked against the amount recorded on the approval, not planner-written task input.
