# Interfaces

Silp has four processes. They share one database and one policy file, and every one of them
goes through the same service layer (`packages/silp_services`), so a rule such as "finance
approves POs up to ₹50 lakh" is enforced once, not once per interface.

| Process | Start | Default port | What it does |
|---|---|---|---|
| API | `make api` | 8000 | REST at `/api/v1`, SSE, OpenAPI at `/docs`, and MCP over HTTP at `/mcp` |
| Worker | `make worker` | none | Runs the executor, wakes waiting tasks, escalates unanswered approvals |
| Bot | `make bot` | 8081 (webhook mode) | Telegram: commands, buttons, notifications |
| MCP (stdio) | `make mcp` | none | The same MCP tools over stdio, for local agents |

## First run

```sh
cp .env.example .env            # then edit it
make migrate                    # creates var/silp.sqlite
make create-admin NAME=Root     # prints an API key once. Save it.
make api                        # in one terminal
make worker                     # in another
```

Without `OPENROUTER_API_KEY` everything still starts. Planning then hands the job to a person
with a message that says the model is not configured, instead of failing.

## Authentication

Every call carries an API key as `X-API-Key: silp_...` or `Authorization: Bearer silp_...`.
Keys are random 256-bit secrets, stored only as a SHA-256 hash, shown once, and revocable.
Each key belongs to a user with a role (`admin`, `project_manager`, `site_engineer`, `finance`,
`viewer`, `service`) and can be limited to some projects. A project a caller may not see
answers `404`, exactly like one that does not exist.

Requests are limited per key (`SILP_RATE_LIMIT`, default 120 a minute); beyond that the answer
is `429` with `Retry-After`. All errors are RFC 7807 `application/problem+json`.

## REST (`/api/v1`)

| Method and path | Purpose |
|---|---|
| `GET /me` | Who the key belongs to |
| `POST /projects`, `GET /projects`, `GET /projects/{id}` | Projects |
| `POST /jobs`, `GET /jobs?project_id=`, `GET /jobs/{id}` | Start a job from plain English, list, inspect |
| `POST /jobs/{id}/confirm-plan` | Release a long plan held for review (optionally dropping tasks) |
| `POST /jobs/{id}/pause`, `/resume` | Pause or resume |
| `POST /jobs/{id}/actions` | Ask for `send_rfq` or `issue_po`. Opens approvals, never executes |
| `POST /jobs/{id}/ask` | Ask a question about the job |
| `GET /jobs/{id}/events?after_seq=` | The job's events |
| `GET /stream/events?after_seq=&limit=` | Server-sent events (also honours `Last-Event-ID`) |
| `POST /documents` (multipart), `GET /artifacts/{id}` | Upload a CSV, XLSX or PDF (20 MB max); download |
| `GET /approvals?mine=true`, `POST /approvals/{id}/decide` | The approval inbox and decisions |
| `GET /skills`, `GET /skills/{name}`, `POST /skills/{name}/run` | Skills and their schemas; run one directly |
| `GET /metrics/costs` | Spend per model, provider (cloud or offline), job, skill and day, plus latency percentiles |
| `GET /overview`, `GET /clock` | Counts, approvals and alerts for the home screen; the clock and whether it is simulated |
| `GET /audit?type=&actor=&job_id=&before_seq=`, `GET /audit.csv` | Newest-first event log (project-scoped) and its CSV export |
| `GET /documents?project_id=`, `GET /artifacts/{id}/preview` | Versioned file list; table or PDF preview |
| `GET /jobs/{id}/bids`, `GET /jobs/{id}/files/{artifact_id}` | Bid comparison and its XLSX |
| `GET /admin/users`, `POST /admin/users`, `POST /admin/telegram/link-code` | Admin only |
| `POST /admin/users/{id}/role` | Change a user's role. Admin only; cannot remove the last admin |
| `POST /register` | **Only when `SILP_DEMO_REGISTER=true`.** Public read-only `viewer` registration; rate-limited; no role choice; shown-once key. Otherwise `401`. Use `POST /admin/users` for production. |
| `GET /admin/policies`, `PUT /admin/policies` | Approval limits and escalation time. Admin only; the worker picks a change up within seconds |
| `POST /sim/clock` | Only when `SILP_SIM_MODE=true`; admin only |
| `GET /healthz`, `GET /readyz` | No key needed |

`POST /skills/{name}/run` refuses irreversible skills. The only way to cause one is to ask for
it with `actions`, and then people decide.

Not built yet: `POST /skills/{id}/decide`, which arrives with the Skill Forge (M8).

## Command Center (web)

The React app is served at `/app/` when `SILP_WEB_DIR` points at its build:

```sh
make web-install && make web-build     # apps/web/dist
SILP_WEB_DIR=apps/web/dist make api    # http://localhost:8000/app/
```

Sign in with an API key. `PYTHONPATH=packages:apps:examples uv run python -m silp_services seed-demo`
loads a demo project that runs the sample BOQ and quotes through the real skills without a model,
and stops at the purchase-order approval. `make web-e2e` runs the browser tests against a fresh
seeded server; `cd apps/web && pnpm a11y` runs the Lighthouse accessibility audit (see
[design.md](design.md)). For development, `make web-dev` serves the app with `/api` proxied to
`127.0.0.1:8000`.

## MCP

See [amber-integration.md](amber-integration.md).

## Telegram

1. Create a bot with BotFather and put its token in `TELEGRAM_BOT_TOKEN`.
2. An admin makes a one-time link code: `POST /api/v1/admin/telegram/link-code {"user_id": ...}`.
3. The user sends `/start <code>` to the bot. Codes are 10 characters, valid 15 minutes, used once.

Commands: `/projects`, `/use <project>`, `/request <text>` (or just type it), `/status [job]`,
`/approvals`, `/help`. Free text ending in `?` is a question about the current job. Send a
CSV, Excel or PDF file and the bot offers to read the bill of materials.

Approvals arrive as a message with **Approve**, **Reject** and **Details** buttons. A typed
"yes" never approves anything; only the buttons do, and the server re-checks the person's role
and limit on every press. The bot also tells you when a job finishes or fails, when it needs
you, and when a delay is detected.

`SILP_TELEGRAM_MODE=polling` (default) needs nothing public. `webhook` needs
`TELEGRAM_WEBHOOK_URL` and `TELEGRAM_WEBHOOK_SECRET`; every update must carry that secret or
it is refused with `403`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `SILP_DB_URL` | `sqlite+aiosqlite:///var/silp.sqlite` | Database |
| `SILP_ARTIFACT_DIR`, `SILP_OUTBOX_DIR` | `var/artifacts`, `var/outbox` | Files and the sandbox mailbox |
| `SILP_MODEL_PROFILE` | `cloud` | `cloud` (OpenRouter) or `offline` (Ollama) |
| `OPENROUTER_API_KEY` | none | Needed for the cloud profile |
| `SILP_SEARCH_PROVIDER` | `registry` | `registry`, `tavily`, `brave`, `searxng` |
| `SILP_SIM_MODE`, `SILP_SIM_SPEED` | `false`, `1` | Simulated clock for demos (`1440` = a day a minute) |
| `SILP_ALLOWED_HOSTS` | none | Public host names the `/mcp` endpoint accepts behind a proxy |
| `SILP_RATE_LIMIT` | `120` | Requests a minute per key |
| `SILP_POLICY_FILE` | `var/policy.yaml` | Approval limits edited in the app; the worker reloads it when it changes |
| `SILP_WEB_DIR` | none | The built web app (`apps/web/dist`), served at `/app/` |
| `SILP_TELEGRAM_MODE` | `polling` | `polling` or `webhook` |

Email goes to a folder (`SILP_OUTBOX_DIR`) as one JSON file per message in this build. A real
SMTP adapter is not written yet.
