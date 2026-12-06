# Deploying Silp on a VPS

Status: **written, not yet run on a real host.** The script and unit files were checked with
`bash -n` and by reading, nothing more. Expect to fix small things on the first run.

## What you need

- An Ubuntu 22.04 or 24.04 VPS, 2 vCPU and 2 GB RAM or more, with ports 80 and 443 open.
- A domain with an A record pointing at it (Caddy needs this to get a certificate).
- `OPENROUTER_API_KEY`. Optional: `TAVILY_API_KEY`, a Telegram bot token.

## Install

```sh
sudo DOMAIN=silp.example.com ./scripts/deploy_vps.sh
```

It installs Docker (for the Skill Forge sandbox), Caddy, Node and uv, clones the repo to
`/opt/silp`, builds the web app, creates `.env` from `.env.example`, runs migrations, installs
`deploy/Caddyfile` and three systemd units (`silp-api`, `silp-worker`, `silp-bot`) and starts them.

Then edit `/opt/silp/.env`, restart (`systemctl restart silp-api silp-worker silp-bot`), create an
admin (`make create-admin NAME=Root`, prints an API key once) and open `https://$DOMAIN/app/`.

## Routes

| Path | Goes to |
|---|---|
| `/telegram/webhook` | bot process, port 8081 |
| everything else (`/app/`, `/api/v1`, `/mcp`, the event stream) | API process, port 8000 |

Set `SILP_ALLOWED_HOSTS=$DOMAIN` so the MCP endpoint accepts requests for your host name.
Telegram needs `TELEGRAM_WEBHOOK_URL=https://$DOMAIN`, `TELEGRAM_WEBHOOK_SECRET` and
`SILP_TELEGRAM_MODE=webhook`.

## Demo data

`sudo -u silp bash -c 'cd /opt/silp && set -a && . ./.env && set +a && python scripts/seed_demo.py'`
loads the demo project. With `SILP_SIM_MODE=true` the clock can be sped up from the Time
machine page. Turn it off for real use.

## Cost

A 2 vCPU / 2 GB instance is about US$10 to 20 a month on most providers. Model spend is separate
and shown on the Costs page; per-task and per-job caps are in `config/models.yaml`.

## Backups

State is `var/silp.sqlite` (plus `-wal`), `var/artifacts` and `var/invented`. Stop the services
or use `sqlite3 var/silp.sqlite ".backup backup.sqlite"` and copy the folders.
