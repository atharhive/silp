<p align="center"><img src="docs/assets/banner.svg" alt="Silp" width="100%"></p>

<p align="center"><b>The procurement teammate your whole site crew shares.</b></p>

<p align="center">
Built by <b>Md. Athar Jamal Makki</b>, <b>Ayush Sarkar</b>, and <b>Akshad Jogi</b><br/>
for the Kaya AI Grand Challenge 2024
</p>

<p align="center">
<img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB">
<img alt="TypeScript" src="https://img.shields.io/badge/typescript-strict-3178C6">
<img alt="License MIT" src="https://img.shields.io/badge/license-MIT-green">
<img alt="MCP" src="https://img.shields.io/badge/MCP-compatible-D97706">
<img alt="Coverage" src="https://img.shields.io/badge/coverage-96%25-brightgreen">
<img alt="Kaya AI Grand Challenge" src="https://img.shields.io/badge/Kaya%20AI%20Grand%20Challenge-Track%2001-1f2937">
<img alt="Conventional Commits" src="https://img.shields.io/badge/commits-conventional-FE5196">
</p>

## What is Silp?

Silp is an autonomous procurement agent for construction sites. You give it a job in plain English ("40 MT of Fe500D TMT and 800 bags of OPC 53 at Block A, Pune, by 20 Dec"). It plans the work, reads the BOQ, finds vendors, sends RFQs, levels the quotes on landed cost, flags lead-time risk, and asks the right person before it spends money.

On Indian sites, procurement lives in WhatsApp chats, phone calls and Excel. Quotes arrive in six places, nobody can say which one was cheapest including GST and freight, and a late delivery is found out on the day. Silp is named after *Shilpa Shastra*, India's ancient science of building.

> **Honest status.** Built and tested: 400 Python tests, 175 web tests, 14 browser tests, 96 % line coverage. Run live on a real model (Claude Haiku 5.5 via OpenRouter): planning, BOQ reading, quote parsing, levelling, lead-time check, PO approvals, and a skill written by the model and tested in the sandbox. Not done: a live search provider (the vendor registry is used), a live Telegram bot, offline-model benchmarks, and any deployment. See [Not done yet](#not-done-yet).

## Why it is different

1. **Every claim carries a citation** to a page, a cell, a calculation or a web source, and a citation that points at nothing is rejected before anyone sees it.
2. **Every result has a confidence** built from source coverage, grounding, self-consistency and parse quality, and low confidence goes to a person instead of onward.
3. **Money moves only with approval.** Sending RFQs and issuing a PO are always human, routed by role and amount (policy is a file an admin can edit live).
4. **It survives being killed.** Work is leased with an idempotency key; if the worker dies the lease expires, another worker resumes, and the same email is not sent twice.
5. **It runs for weeks in seconds.** A simulated clock lets a demo run vendor replies, delays and escalations at up to 1440x.
6. **It writes its own tools, safely.** When no skill fits, the Skill Forge writes one, scans it, tests it in a sandbox, and an admin approves it before it can run.
7. **Any agent can use it.** The same capabilities are available over MCP, REST, Telegram and the web app, through one permission layer.

## Architecture

```mermaid
flowchart LR
  T[Site team<br/>Telegram + web] --> G[Gateway<br/>auth, roles, scope]
  A[Amber / any agent<br/>MCP] --> G
  G --> P[Planner<br/>job to task DAG]
  P --> E[Executor<br/>leases, retries]
  E --> S[Specialist skills<br/>BOM, vendors, RFQ, levelling, risk, PO]
  S --> TR[Trust layer<br/>citations, grounding, confidence]
  TR --> AP{Approval<br/>needed?}
  AP -- yes --> H[Person on Telegram or web]
  AP -- no --> E
  H --> E
  E --> D[(Event store<br/>SQLite)]
```

Four processes share one database and one permission layer (`silp_services.SilpApp`). REST, MCP, Telegram and the web app are thin shells over it. Models are reached through a router with a cloud profile (OpenRouter) and an offline profile (Ollama). The design write-up is in [docs/design.md](docs/design.md) and the decisions are in [docs/adr](docs/adr).

### A. System

```mermaid
flowchart TB
  subgraph Clients
    WEB[Web browser<br/>React SPA apps/web]
    TG[Telegram users]
    MCPC[Amber / MCP clients<br/>examples/amber_client]
    REST[REST clients<br/>examples/curl]
  end
  subgraph Edge
    CADDY[Caddy<br/>TLS, static files, proxy<br/>deploy/Caddyfile]
  end
  subgraph Processes
    API[apps/silp_api<br/>FastAPI: auth, REST, SSE]
    MCPS[apps/silp_mcp<br/>MCP stdio + HTTP]
    BOT[apps/silp_bot<br/>aiogram]
    WORK[apps/silp_worker<br/>executor, scheduler, reaper]
  end
  subgraph Core[Core packages]
    SVC[packages/silp_services<br/>SilpApp: RBAC and scope]
    PLAN[packages/silp_core/planner]
    EXEC[packages/silp_core/executor]
    POL[packages/silp_core/policy]
    TRUST[packages/silp_core/trust]
    EVT[packages/silp_core/events]
    CLK[packages/silp_core/clock.py<br/>SystemClock / SimClock]
    FORGE[packages/silp_forge<br/>scanner, sandbox, author]
  end
  subgraph Skills[packages/silp_skills]
    SK1[bom_extractor]
    SK2[vendor_discovery]
    SK3[rfq_manager]
    SK4[bid_leveler]
    SK5[leadtime_risk]
    SK6[po_manager]
    SK7[status_qa]
    INV[invented skills<br/>sandbox]
  end
  subgraph Adapters[packages/silp_adapters]
    LLM[llm: router<br/>OpenRouter / Ollama]
    SRCH[search.py]
    MAIL[mail.py]
    DOC[documents.py]
    ART[artifacts.py]
  end
  subgraph Data
    DB[(SQLite WAL<br/>events, projections, model_calls)]
    FILES[(artifact files)]
    INVD[(var/invented)]
  end
  WEB -- HTTPS --> CADDY
  REST -- HTTPS --> CADDY
  MCPC -- MCP JSON-RPC --> CADDY
  TG -- Telegram Bot API --> BOT
  CADDY -- "/api/v1, /stream/events (SSE)" --> API
  CADDY -- "/mcp" --> MCPS
  API --> SVC
  MCPS --> SVC
  BOT --> SVC
  WORK --> EXEC
  SVC --> PLAN
  SVC --> POL
  EXEC --> TRUST
  EXEC --> SK1 & SK2 & SK3 & SK4 & SK5 & SK6 & SK7 & INV
  PLAN --> LLM
  SK1 --> DOC
  SK2 --> SRCH
  SK3 --> MAIL
  SVC --> FORGE
  FORGE -- "subprocess / Docker" --> INV
  FORGE --> INVD
  LLM -- HTTPS --> OR[(OpenRouter / Ollama)]
  MAIL -- SMTP --> SMTP[(Mail server)]
  EXEC -- SQL --> DB
  EVT -- SQL --> DB
  CLK --> EXEC
  ART --> FILES
```

### B. A job from message to delivery

```mermaid
sequenceDiagram
  actor Eng as Site engineer
  participant Bot as Telegram bot
  participant GW as SilpApp
  participant Pl as Planner
  participant Ex as Executor
  participant Sk as Skills
  participant Tr as Trust layer
  participant Ev as Event store
  actor PM as Project manager
  actor Fin as Finance
  Eng->>Bot: need 40 MT TMT and 800 bags OPC at Block A by 20 Dec
  Bot->>GW: submit job
  GW->>Pl: plan
  Pl-->>GW: task DAG
  GW->>Ev: job_created, plan_created
  loop each task
    Ex->>Sk: run skill (bom_extractor, vendor_discovery, rfq_manager ...)
    Sk-->>Ex: envelope
    Ex->>Tr: validate citations, grounding, confidence
    Tr-->>Ex: accepted or needs a person
    Ex->>Ev: skill_finished
  end
  Ex->>PM: approval to send RFQs
  PM-->>Ex: approve
  Note over Ex: policy check, then send
  Ex->>Ex: wait for replies (scheduler)
  Ex->>Sk: parse_quote, bid_leveler, leadtime_risk
  Ex->>Fin: PO approval, routed by amount
  Fin-->>Ex: approve
  Ex->>Sk: po_manager
  Ex->>Eng: delivery tracking and notifications
```

### C. Durability and resume

```mermaid
flowchart TD
  L[Lease the task<br/>executor.py] --> K[Idempotency key<br/>from task id]
  K --> SE[Side effect<br/>for example send RFQ email]
  SE --> AP[Append event]
  AP --> RL[Release lease]
  W[Worker killed] -.-> X[Lease expires]
  X --> R[Reaper returns task to pending<br/>task_lease_expired]
  R --> N[New worker leases it]
  N --> K2[Same idempotency key]
  K2 --> M{Mail adapter has seen it?}
  M -- yes --> SKIP[Skip: no duplicate email]
  M -- no --> SE
```

### D. Skill Forge

```mermaid
stateDiagram-v2
  [*] --> gap_detected
  gap_detected --> drafting: ask for a skill
  drafting --> static_scan
  static_scan --> sandbox_testing: no errors
  static_scan --> repairing: errors, first time
  sandbox_testing --> pending_approval: tests pass
  sandbox_testing --> repairing: tests fail, first time
  repairing --> static_scan
  static_scan --> rejected: errors again
  sandbox_testing --> rejected: tests fail again
  pending_approval --> active: admin approves
  pending_approval --> rejected: admin rejects
  active --> deprecated
  rejected --> [*]
```

## Quickstart

Needs [uv](https://docs.astral.sh/uv/). Node 22 and pnpm are needed only for the web app. There is no `make up` or Docker Compose file yet.

```sh
git clone https://github.com/atharhive/silp && cd silp
cp .env.example .env
uv sync
make migrate
make create-admin NAME=Root           # prints an API key once
make web-install web-build
make api                              # http://localhost:8000/app/  (SILP_WEB_DIR=apps/web/dist)
python -m silp_services seed-demo     # loads a demo that needs no model
make worker                           # in a second terminal
```

For real jobs set `OPENROUTER_API_KEY` in `.env`. For the Skill Forge to write skills it needs a model too; without one you can still submit a skill by hand and review it.

**Search provider:** Set `SILP_SEARCH_PROVIDER=tavily` and `TAVILY_API_KEY=your_key` to enable real vendor discovery. Tavily offers 1,000 free searches/month. For 2,000+ searches, use multiple keys comma-separated: `TAVILY_API_KEY=key1,key2` and searches will round-robin across keys automatically.

## Run it entirely in your own cloud

Silp is built so a firm can run all of it inside its own network. There is no hosted service to depend on.

- **One box, four processes.** API, worker, bot and MCP share one database and one permission layer. The database is a SQLite file by default.
- **Your sandbox.** Skills the agent writes run in your own Docker (no network, read-only, 512 MB).
- **Your models.** `SILP_MODEL_PROFILE=offline` sends every model call to [Ollama](https://ollama.com) at `OLLAMA_BASE_URL`, and a socket guard refuses any non-local connection in that mode. `cloud` and `cloud-lite` use OpenRouter instead; switching is one setting.
- **Your files.** Documents, artifacts and invented skills live in folders you choose (`SILP_ARTIFACT_DIR`, `SILP_FORGE_DIR`).

The offline path is implemented and tested with fakes. Its speed and accuracy on real hardware are **not benchmarked**.

## Live run

The recorded demo ran on `cloud-lite` (Claude Haiku 5.5 for every role). Two planned jobs and one invented skill took 5 model calls and cost about ₹0.8 (US$0.009) in total; a planning call costs about ₹0.1. Running the real model found and fixed four bugs that the scripted tests could not (task inputs came back empty, the model did not know file ids, the request had no token cap, and a skill could be planned with input it would refuse). See `docs/video/` to rerun it: `bash docs/video/prepare.sh` starts a clean stack and `node docs/video/record.mjs` replays the walkthrough.

## Use from Amber (any MCP agent)

Create a key with the `service` role and point the client at `/mcp`. The full guide and a runnable client are in [docs/amber-integration.md](docs/amber-integration.md) and `examples/amber_client`.

```json
{ "mcpServers": { "silp": { "type": "http", "url": "https://silp.example.com/mcp",
  "headers": { "X-API-Key": "silp_..." } } } }
```

## REST API

```sh
curl -H "X-API-Key: $KEY" localhost:8000/api/v1/jobs
curl -H "X-API-Key: $KEY" -X POST localhost:8000/api/v1/jobs -H 'content-type: application/json' \
  -d '{"project_id":"...","text":"40 MT Fe500D TMT at Block A by 20 Dec"}'
curl -H "X-API-Key: $KEY" localhost:8000/api/v1/inventions
```

Docs at `/docs`. More in [docs/interfaces.md](docs/interfaces.md) and `examples/curl`.

## Telegram

Telegram is built, tested without a bot token, and not yet run against Telegram. To switch it on: create a bot with @BotFather, put the token in `TELEGRAM_BOT_TOKEN`, run `make bot`. An admin issues a one-time link code (`POST /api/v1/admin/telegram/link-code`) and the user sends it to the bot. The bot is covered by tests that run without a token; it has not been run against Telegram.

## Trust and safety

Citations, grounding and confidence are checked by `packages/silp_core/trust` on every skill result. Irreversible actions (sending RFQs, issuing POs, activating a skill) always need a person. Invented skills pass a static scan, run in a Docker sandbox (no network, read-only, 512 MB) and need admin approval ([ADR 0006](docs/adr/0006-skill-sandbox.md)). Without Docker the sandbox is weaker and says so on screen.

## Accuracy

Held-out set, deterministic skills, synthetic data, no model called. Report: [evals/reports](evals/reports). Reproduce with `make eval`.

| Metric | Result |
|---|---|
| BOM line-item precision / recall / F1 (15 BOQs) | 1.00 / 1.00 / 1.00 |
| Landed-cost error (MAPE, 15 comparisons) | 0.00 % |
| Scope-gap recall, false gaps | 1.00, 0 |
| Top-1 vendor ranking (10 unambiguous cases) | 1.00 |
| Lead-time risk-level accuracy (91 lines) | 1.00 |
| Claims with a real citation (194) | 100 % |
| Calibration error (ECE) | 0.006 |

These show the arithmetic and parsing are right. They do not show the agent is right on scanned PDFs, messy quotes or real vendors, and the model-backed paths (planning, PDF extraction) are not measured at all. Cost and latency per run with real models are not reported because no model was run. See [data/eval/README.md](data/eval/README.md).

## Screenshots

Captured from the seeded demo (`python scripts/seed_demo.py`), dark theme.

| Overview | Job graph |
|---|---|
| ![Overview](docs/assets/screenshots/overview.png) | ![Job](docs/assets/screenshots/job.png) |
| **Approvals** | **Bid comparison** |
| ![Approvals](docs/assets/screenshots/approvals.png) | ![Bids](docs/assets/screenshots/bids.png) |
| **Inventions** | |
| ![Inventions](docs/assets/screenshots/inventions.png) | |

## Project structure

```
apps/        silp_api  silp_worker  silp_bot  silp_mcp  web (React)
packages/    silp_core (planner, executor, policy, trust, events)  silp_services
             silp_skills  silp_forge  silp_adapters  silp_db  silp_schemas
evals/       harness and reports        data/   samples and eval sets
docs/        design, interfaces, ADRs, demo script, deployment, pitch
```

## Testing

`make lint type test` (Python), `make web-test web-lint` and `make web-e2e` (web), `make eval` (accuracy). The e2e baselines are Linux Chromium only and are not run in CI.

## Deployment

[docs/deployment.md](docs/deployment.md): a VPS with Caddy for HTTPS. `scripts/deploy_vps.sh` is written and syntax-checked (`bash -n`) but has not been run on a real host.

## Data sources

[data/SOURCES.md](data/SOURCES.md). Everything is synthetic or self-created. No confidential data, no real people, no real vendors.

## Not done yet

- No live search provider (the vendor registry is used) and no live Telegram bot; both are ready to configure.
- No deployment, by choice. `scripts/deploy_vps.sh` exists but has not been run.
- No SMTP delivery (mail is written to files); no Docker Compose or `make up`.
- No measurement of the offline model, scanned PDFs, or accuracy on real vendors' documents.
- The unit table does not know `sheet`; those lines are reported as gaps.
- A user's role cannot be changed after creation.
- The Skill Forge is started on request; it does not yet start itself when the planner reports a gap.

## Roadmap

WhatsApp, deeper ERP and accounts integration, vendor scorecards from delivery history, GRN matching, a real-world labelled eval set.

## Team

Team members and affiliation: to be filled in before submission.

## Acknowledgements

- [Hermes Agent](https://hermes-agent.nousresearch.com/) by Nous Research (MIT): inspiration and an optional engine for the Skill Forge.
- [unslop](https://heydamir.design/unslop) by Damir Sokolovsky (CC BY 4.0) and [taste-skill](https://github.com/Leonxlnx/taste-skill) (MIT): design review method and frontend rules ([ADR 0005](docs/adr/0005-design-skills.md)).
- Model Context Protocol, FastAPI, FastMCP, SQLAlchemy, aiogram, pdfplumber, openpyxl, React, Vite, Tailwind, TanStack Query, Playwright, Lighthouse.

## License

MIT. See [LICENSE](LICENSE).
