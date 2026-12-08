#!/usr/bin/env bash
# Start a clean live stack for recording: real models (cloud-lite = Claude Haiku 5.5 via OpenRouter),
# an empty database, one project with the sample BOQ uploaded. Writes the admin key to out/key.
# Needs OPENROUTER_API_KEY in .env (or PROFILE=google and GOOGLE_API_KEY). Usage: bash docs/video/prepare.sh   (then: node docs/video/record.mjs)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/../.." && pwd)"
data="${DATA:-$(mktemp -d)}"; mkdir -p "$here/out"; cd "$root"
set -a; . ./.env; set +a
export PYTHONPATH=packages:apps:examples SILP_MODEL_PROFILE=${PROFILE:-cloud-lite} SILP_SIM_MODE=true SILP_SEARCH_PROVIDER=registry SILP_RATE_LIMIT=100000 SILP_PORT=8790
export SILP_DB_URL="sqlite+aiosqlite:///$data/s.sqlite" SILP_ARTIFACT_DIR="$data/art" SILP_OUTBOX_DIR="$data/out" SILP_FORGE_DIR="$data/forge" SILP_POLICY_FILE="$data/pol.yaml" SILP_WEB_DIR="$root/apps/web/dist"
for p in $(ps aux | grep -E "python -m silp_(api|worker)" | grep -v grep | awk '{print $2}'); do kill "$p"; done; sleep 1
uv run python -m silp_services migrate >/dev/null
uv run python -m silp_services create-admin Root | tail -1 > "$here/out/key"
(uv run python -m silp_api > "$here/out/api.log" 2>&1 &)
(uv run python -m silp_worker > "$here/out/worker.log" 2>&1 &)
for _ in $(seq 1 40); do curl -sf localhost:8790/readyz >/dev/null && break; sleep 1; done
H="X-API-Key: $(cat "$here/out/key")"; B=localhost:8790/api/v1
P=$(curl -s -H "$H" -H 'content-type: application/json' -d '{"name":"Block A office","location":"Baner, Pune"}' $B/projects | python3 -c "import sys,json;print(json.load(sys.stdin)['id'])")
curl -s -H "$H" -F project_id="$P" -F file=@data/samples/boqs/office_block_boq.csv $B/documents >/dev/null
echo "ready: project $P, key in docs/video/out/key"
