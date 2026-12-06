#!/usr/bin/env bash
# Starts a fresh Silp for the browser tests: empty database, the demo project seeded, the built app
# served at /app/. Writes the demo admin key to e2e/.state/key for the tests to sign in with.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
data="$(mktemp -d)"
mkdir -p "$here/.state"
cd "$root"
export PYTHONPATH="packages:apps:examples"
export SILP_DB_URL="sqlite+aiosqlite:///$data/e2e.sqlite"
export SILP_ARTIFACT_DIR="$data/artifacts" SILP_OUTBOX_DIR="$data/outbox"
export SILP_POLICY_FILE="$data/policy.yaml" SILP_WEB_DIR="$root/apps/web/dist"
export SILP_SIM_MODE=true SILP_SIM_SPEED=1 SILP_SEARCH_PROVIDER=registry
export SILP_RATE_LIMIT=100000  # a page load makes many calls; the limit has its own tests
export OPENROUTER_API_KEY=""  # the tests never call a model
uv run python -m silp_services seed-demo | tail -1 > "$here/.state/key"
exec uv run uvicorn silp_api.main:create --factory --host 127.0.0.1 --port "${PORT:-8765}" --log-level warning
