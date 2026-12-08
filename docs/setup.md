# Setup

## Fastest: Docker Compose

```sh
cp .env.example .env
```

Edit `.env`. **Only these basics are needed.**

```ini
DOMAIN=localhost
SILP_MODEL_PROFILE=google
GOOGLE_API_KEY=...

# or: SILP_MODEL_PROFILE=cloud + OPENROUTER_API_KEY=...
# or: SILP_MODEL_PROFILE=offline + local Ollama
SILP_ALLOWED_HOSTS=localhost
```

Start **everything**:

```sh
docker compose up -d --build
```

Create an **admin key**; it is printed **once**:

```sh
docker compose run --rm api /app/.venv/bin/python -m silp_services create-admin Root
```

Save the returned `silp_...`. Open **`https://localhost/app/`**.  
On localhost, accept/trust Caddy's local certificate if your browser warns.  

**Login:** choose **API key**, paste `silp_...`, press **Sign in**.  
Not a name, not a password, not Register.

No key yet? Only an admin can create one. A user can create a read-only `viewer` key instead **only if `SILP_DEMO_REGISTER=true`.** Register asks for your **name**, not an API key; the returned `silp_...` then goes in API key. `false` (default) disables it. **Disposable read-only demos only.** No caller-chosen `admin`, `project_manager`, `finance`, or `service`; admin can change roles. 

Roles: `admin`, `project_manager`, `site_engineer`, `finance`, `viewer`, `service`.  
One `/app` app; no per-role portals; server checks permissions.

## What Docker runs

One root **`Dockerfile`**, one `silp:local`-style app image. Compose services:

- `migrate` — one-shot DB migration; automatically runs first
- `api` — REST + SSE + MCP + **web `/app`** + API key + approvals + artifacts
- `worker` — runs planned tasks + skills + retries + scheduler + escalation + housekeeping
- `caddy` — public HTTPS reverse proxy; not a second Dockerfile
- optional `bot`, `mcp` profiles

You don’t need two Dockerfiles. `api` + `worker` are **two containers**, same image, different commands. Web doesn’t need Node at runtime; it was built into `api`. **Without `worker`, jobs aren’t executed.**

Useful:

```sh
docker compose logs -f
docker compose restart
docker compose stop                    # stop; does not delete data
```

## Create a demo project

**No separate seed database needed:**

1. Public landing `/` → **Open Silp** → `/app`; sign in as `admin`, `project_manager`, or appropriate team user; **read-only `viewer` can't create**.
2. **Jobs → New project**; enter name + location.
3. **Files → Upload**; choose CSV, XLSX or PDF bill of materials (BOQ).
4. **Jobs → New request**; pick project; type e.g. `40 MT Fe500D TMT at Block A, Pune, by 20 Dec`; **Start**.
5. Answer approvals/handoffs when asked. 

**Register creates `viewer`, not admin.** Use `make create-admin` / Docker `create-admin` for admin key. 

**No-model, fully seeded demo** (fresh DB; stops at PO approval):

```ini
SILP_SEARCH_PROVIDER=registry   # sample vendors only; no live web
# no model key needed
```

```sh
# Docker Compose, after editing .env and restarting api + worker:
docker compose run --rm api /app/.venv/bin/python -m silp_services seed-demo
```

`seed-demo` fails if `Block A office (demo)` already exists; use a fresh DB or create a new project instead.  
No-model `seed-demo` doesn’t disable web search; set `SILP_SEARCH_PROVIDER=registry`. 

## Public VPS at `silp.releases.fun`

1. VPS with Docker + Compose; SSH access; internet.
2. DNS **A** record `silp.releases.fun` → VPS public IPv4.
3. Ports **80 + 443** open.
4. `.env`:

```ini
DOMAIN=silp.releases.fun             # no https://
SILP_ALLOWED_HOSTS=silp.releases.fun
SILP_MODEL_PROFILE=google
GOOGLE_API_KEY=...
SILP_SIM_MODE=false
SILP_DEMO_REGISTER=false             # true only for disposable read-only demo
```

5. Run `docker compose up -d --build`.
6. Create admin key using command above.
7. Open **`https://silp.releases.fun/app/`** and sign in with `silp_...`. 

Data persists in named volume `silp_data`; Caddy certs in `caddy_data`.  
Back up `silp_data`, artifacts, invented skills, `.env`, `policy`. 

## Without Docker

```sh
cp .env.example .env                  # edit model key
uv sync
make migrate
make create-admin NAME=Root           # prints silp_... once
make web-install web-build

SILP_WEB_DIR=apps/web/dist make api   # terminal 1
make worker                           # terminal 2
```

URL `http://localhost:8000/app/`; public landing `http://localhost:8000/`. `SILP_WEB_DIR` can be in `.env`.  
No-model demo: `PYTHONPATH=packages:apps:examples uv run python -m silp_services seed-demo`. 

Checks: `make lint type test`, `make web-lint web-test web-e2e web-build`, `make eval`. 

## Old `scripts/deploy_vps.sh`

Not needed for Docker Compose. It is a separate **bare-metal Ubuntu 22.04/24.04 root installer**:
installs Caddy + Docker + Node + pnpm + uv; clones `REPO` + `REF`; writes `/opt/silp`; creates
systemd `silp-api` + `silp-worker` + optional `silp-bot`; configures Caddy; needs `DOMAIN`;
would clone remote repo, not unpushed local changes. **Not used.** Full architecture:
[SILP_PRD.md](../SILP_PRD.md) / [docs/interfaces.md](interfaces.md).
