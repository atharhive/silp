#!/usr/bin/env bash
# Install Silp on a fresh Ubuntu 22.04/24.04 VPS. Run as root: DOMAIN=silp.example.com ./scripts/deploy_vps.sh
# Idempotent: safe to run again to update. NOT yet run on a real host (see docs/deployment.md).
set -euo pipefail

: "${DOMAIN:?set DOMAIN to the host name that points at this machine}"
REPO="${REPO:-https://github.com/atharhive/silp}"
REF="${REF:-main}"
APP=/opt/silp

apt-get update -y
apt-get install -y --no-install-recommends git curl ca-certificates caddy docker.io nodejs npm
npm install -g pnpm@9

id silp >/dev/null 2>&1 || useradd --system --create-home --home-dir "$APP" --shell /usr/sbin/nologin silp
usermod -aG docker silp   # the Skill Forge sandbox runs in Docker
docker pull python:3.12-alpine

if [ -d "$APP/.git" ]; then git -C "$APP" fetch --depth 1 origin "$REF" && git -C "$APP" checkout -q FETCH_HEAD
else git clone --depth 1 --branch "$REF" "$REPO" "$APP"; fi
chown -R silp:silp "$APP"

command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
sudo -u silp bash -c "cd $APP && uv sync --frozen && cd apps/web && pnpm install --frozen-lockfile && pnpm build"

if [ ! -f "$APP/.env" ]; then
  cp "$APP/.env.example" "$APP/.env"
  sed -i "s|^SILP_SIM_MODE=.*|SILP_SIM_MODE=true|; s|^SILP_ALLOWED_HOSTS=.*|SILP_ALLOWED_HOSTS=$DOMAIN|" "$APP/.env"
  chown silp:silp "$APP/.env"; chmod 600 "$APP/.env"
  echo ">> Edit $APP/.env: set OPENROUTER_API_KEY (and TAVILY_API_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_WEBHOOK_URL=https://$DOMAIN, TELEGRAM_WEBHOOK_SECRET)."
fi

sudo -u silp bash -c "cd $APP && mkdir -p var && set -a && . ./.env && set +a && make migrate"

sed "s/silp.example.com/$DOMAIN/" "$APP/deploy/Caddyfile" > /etc/caddy/Caddyfile
cp "$APP"/deploy/silp-*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now silp-api silp-worker
grep -q '^TELEGRAM_BOT_TOKEN=.\+' "$APP/.env" && systemctl enable --now silp-bot || echo ">> No TELEGRAM_BOT_TOKEN: bot not started."
systemctl reload caddy || systemctl restart caddy

echo ">> Create the first admin:  sudo -u silp bash -c 'cd $APP && set -a && . ./.env && set +a && make create-admin NAME=Root'"
echo ">> Then open https://$DOMAIN/app/"
