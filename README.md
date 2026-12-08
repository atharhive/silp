<p align="center"><img src="docs/assets/banner.svg" alt="Silp" width="100%"></p>

<h3 align="center">The procurement teammate your whole site crew shares.</h3>

<p align="center">
Tell it what the site needs in plain English. It reads the BOQ, asks vendors for quotes,<br/>
compares them on <b>landed cost</b>, flags late deliveries, and <b>waits for a person</b> before any money moves.
</p>

<p align="center">
  <a href="https://silp.releases.fun"><b>Try it live</b></a> &nbsp;·&nbsp;
  <a href="#demo-video">Demo video</a> &nbsp;·&nbsp;
  <a href="#how-it-is-built">Architecture</a> &nbsp;·&nbsp;
  <a href="docs/setup.md">Run your own</a> &nbsp;·&nbsp;
  <a href="docs/design.md">Design write-up</a> &nbsp;·&nbsp;
  <a href="docs/pitch/deck.pdf">Pitch deck</a> (<a href="docs/pitch/deck.pptx">pptx</a>)
</p>

<p align="center">
<a href="https://silp.releases.fun"><img alt="Live" src="https://img.shields.io/badge/live-silp.releases.fun-e8a33d"></a>
<img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB">
<img alt="TypeScript" src="https://img.shields.io/badge/typescript-strict-3178C6">
<img alt="MCP" src="https://img.shields.io/badge/MCP-compatible-D97706">
<img alt="Tests" src="https://img.shields.io/badge/tests-413%20py%20%C2%B7%20181%20web-brightgreen">
<img alt="Coverage" src="https://img.shields.io/badge/coverage-96%25-brightgreen">
<img alt="License MIT" src="https://img.shields.io/badge/license-MIT-green">
</p>

<p align="center">
Built by <b>Md. Athar Jamal Makki</b>, <b>Ayush Sarkar</b> and <b>Akshad Jogi</b> for the <b>Kaya AI Grand Challenge</b>, Track 01.
</p>

---

## The problem

On Indian construction sites, buying materials happens in WhatsApp groups, phone calls and Excel. Quotes arrive in six places, nobody can say which one is really cheapest once **GST and freight** are in, and a late delivery is found out on the day it was due.

## What Silp does

| You say | Silp does |
|---|---|
| *"40 MT Fe500D TMT and 800 bags OPC 53 at Block A, Pune, by 20 Dec"* | Turns it into a plan you can read: a graph of small, checked steps |
| *(uploads the BOQ)* | Reads every line of the CSV, Excel or PDF and cites its row or page |
| | Finds vendors and drafts the RFQ, then **stops for the project manager** before sending |
| *(uploads three vendor quotes)* | Levels them on landed cost, shows lines a vendor skipped as gaps (never as zero), and checks lead times against the site date |
| | Drafts the PO and routes it by amount: **PM up to ₹5 lakh, Finance up to ₹50 lakh, Admin above** |

Silp is named after *Shilpa Shastra*, India's ancient science of building.

## Try it in a minute

1. Open **[silp.releases.fun](https://silp.releases.fun)** and click **Open Silp**.
2. Choose **Create a read-only account**, type your name, and you are in. No password; the key it shows you is your login.
3. Open **Block A office (demo)**: a seeded job stopped at purchase-order approval, with its bid comparison, citations and audit trail.

Read-only accounts can look at everything and change nothing. A team gets real roles from an admin on the **Team** page.

## Demo video

A five-minute walkthrough of the real app on a real model (Gemini): planning, BOQ reading, RFQ approval, bid levelling, PO approval, and a skill the model writes for itself. The narration and its timings are in **[docs/video/SCRIPT.md](docs/video/SCRIPT.md)**; to record it again, see [docs/video/README.md](docs/video/README.md).

## Screenshots

| A job as a plan | Approval with evidence |
|---|---|
| ![Job](docs/assets/screenshots/job.png) | ![Approvals](docs/assets/screenshots/approvals.png) |
| **Bids levelled on landed cost** | **A skill Silp wrote, scanned and tested** |
| ![Bids](docs/assets/screenshots/bids.png) | ![Inventions](docs/assets/screenshots/inventions.png) |
| **Overview** | **What every model call cost** |
| ![Overview](docs/assets/screenshots/overview.png) | ![Costs](docs/assets/screenshots/costs.png) |

## Why the numbers hold up

| Promise | How it is enforced |
|---|---|
| **Every figure has a source** | Claims cite a BOQ row, a quote cell, a PDF page, a calculation or a web page. A citation that points at nothing is rejected before anyone sees it. |
| **Unsure results go to a person** | Confidence is built from source coverage, grounding, self-consistency and parse quality. Low confidence is handed over, not passed on. |
| **Money moves only with approval** | Sending RFQs and issuing POs always wait for a human, routed by role and amount. The policy is a file an admin edits live. |
| **It survives being killed** | Work is leased with an idempotency key. If a worker dies, another resumes the same step and the same email is not sent twice. |
| **It writes its own tools, safely** | When no skill fits, the Skill Forge writes one, scans it, tests it in a sandbox, and an admin approves it before it can run. |
| **Weeks of procurement in seconds** | A simulated clock runs vendor replies, delays and escalations at up to 1440x for demos and tests. |
| **Any agent can use it** | Web, Telegram, REST and MCP share one permission layer and one audit log. |

## How it is built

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

Four processes share one database and one permission layer (`silp_services.SilpApp`). REST, MCP, Telegram and the web app are thin shells over it. Models are reached through a router with cloud profiles (OpenRouter, Google) and an offline one (Ollama). The design write-up is in [docs/design.md](docs/design.md) and the decisions are in [docs/adr](docs/adr).

<details>
<summary><b>System diagram</b></summary>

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
</details>

<details>
<summary><b>A job from message to delivery</b></summary>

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
</details>

<details>
<summary><b>Durability and resume</b></summary>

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
</details>

<details>
<summary><b>Skill Forge lifecycle</b></summary>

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
</details>

## Run your own

**Docker Compose (local or a VPS, with automatic HTTPS):** follow [docs/setup.md](docs/setup.md). The live site runs exactly this: API, worker and Telegram bot behind Caddy.

**From source** (needs [uv](https://docs.astral.sh/uv/); Node 22 and pnpm only for the web app):

```sh
git clone https://github.com/atharhive/silp && cd silp
cp .env.example .env                  # add GOOGLE_API_KEY or OPENROUTER_API_KEY
uv sync && make migrate
make create-admin NAME=Root           # prints an API key once
make web-install web-build
make api                              # http://localhost:8000
make worker                           # second terminal
python -m silp_services seed-demo     # optional: a demo that needs no model
```

**Models.** Pick one with `SILP_MODEL_PROFILE`:

| Profile | Models | Use |
|---|---|---|
| `google` | Gemini Flash Lite, with automatic fallback when it is overloaded | the live site |
| `cloud` | Claude Sonnet 5.5 plans, Claude Haiku 5.5 extracts (OpenRouter) | best quality |
| `cloud-lite` | Claude Haiku 5.5 for every role | about 20x cheaper per call |
| `offline` | Ollama on your own machine; a socket guard refuses any non-local call | nothing leaves your network |

**Vendor search.** Set `SILP_SEARCH_PROVIDER=tavily` and `TAVILY_API_KEY` for live web search (comma-separate several keys to rotate them); otherwise the vendor registry is used.

**Everything stays yours.** Database (SQLite by default), documents, artifacts and invented skills live in folders you choose (`SILP_ARTIFACT_DIR`, `SILP_FORGE_DIR`). Invented skills run in your own Docker sandbox (no network, read-only, 512 MB).

## Use it from another agent (MCP) or the API

Create a key with the `service` role and point any MCP client at `/mcp`. Full guide and a runnable client: [docs/amber-integration.md](docs/amber-integration.md) and `examples/amber_client`.

```json
{ "mcpServers": { "silp": { "type": "http", "url": "https://silp.example.com/mcp",
  "headers": { "X-API-Key": "silp_..." } } } }
```

REST, with interactive docs at `/docs`. More in [docs/interfaces.md](docs/interfaces.md) and `examples/curl`.

```sh
curl -H "X-API-Key: $KEY" localhost:8000/api/v1/jobs
curl -H "X-API-Key: $KEY" -X POST localhost:8000/api/v1/jobs -H 'content-type: application/json' \
  -d '{"project_id":"...","text":"40 MT Fe500D TMT at Block A by 20 Dec"}'
curl -H "X-API-Key: $KEY" localhost:8000/api/v1/inventions
```

**Telegram.** Create a bot with @BotFather, set `TELEGRAM_BOT_TOKEN`, and run the bot (`make bot`, or the `bot` profile in Docker Compose). An admin issues a one-time link code (`POST /api/v1/admin/telegram/link-code`) and the user sends it to the bot.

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

These show the arithmetic and parsing are right. They do not show the agent is right on scanned PDFs, messy quotes or real vendors, and the model-backed paths (planning, PDF extraction) are not measured. See [data/eval/README.md](data/eval/README.md).

## Honest status

**Built and tested:** 413 Python tests, 181 web tests, 14 browser tests, 96 % line coverage.

**Run live on real models.** The first live runs used Claude Haiku 5.5 (two jobs and an invented skill for about ₹0.8 in total). Re-recording the demo on Gemini found four more bugs that scripted tests could not, all now fixed and covered by tests: a retired fallback model, quote parsers planned without the BOM they match against, a skill refused over an unused import, and a document id the model miscopied.

**Deployed** at [silp.releases.fun](https://silp.releases.fun) with Docker Compose and Caddy; the Telegram bot runs there with its webhook registered.

**Not done yet**

- No SMTP delivery (mail is written to files).
- The offline model, scanned PDFs and real vendors' documents are not measured.
- The unit table does not know `sheet`; those lines are reported as gaps.
- The Skill Forge starts on request; it does not yet start itself when the planner reports a gap.
- If a model has to replan after a failure, the new plan can still leave out a step a later skill needs.

**Roadmap:** WhatsApp, deeper ERP and accounts integration, vendor scorecards from delivery history, GRN matching, a real-world labelled eval set.

## Project structure

```
apps/        silp_api  silp_worker  silp_bot  silp_mcp  web (React)
packages/    silp_core (planner, executor, policy, trust, events)  silp_services
             silp_skills  silp_forge  silp_adapters  silp_db  silp_schemas
evals/       harness and reports        data/   samples and eval sets
docs/        design, interfaces, ADRs, demo video, deployment, pitch
```

**Checks:** `make lint type test` (Python), `make web-test web-lint` and `make web-e2e` (web), `make eval` (accuracy).

**Data:** everything is synthetic or self-created; no confidential data, real people or real vendors ([data/SOURCES.md](data/SOURCES.md)).

## Acknowledgements

- [Hermes Agent](https://hermes-agent.nousresearch.com/) by Nous Research (MIT): inspiration and an optional engine for the Skill Forge.
- [unslop](https://heydamir.design/unslop) by Damir Sokolovsky (CC BY 4.0) and [taste-skill](https://github.com/Leonxlnx/taste-skill) (MIT): design review method and frontend rules ([ADR 0005](docs/adr/0005-design-skills.md)).
- Model Context Protocol, FastAPI, FastMCP, SQLAlchemy, aiogram, pdfplumber, openpyxl, React, Vite, Tailwind, TanStack Query, Playwright, Lighthouse.

## License

MIT. See [LICENSE](LICENSE).
