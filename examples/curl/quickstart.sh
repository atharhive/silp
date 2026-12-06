#!/usr/bin/env bash
# A tour of the REST API with curl. Usage: SILP_KEY=silp_... ./quickstart.sh [base_url]
set -euo pipefail
BASE="${1:-http://127.0.0.1:8000}/api/v1"
H=(-H "X-API-Key: ${SILP_KEY:?set SILP_KEY to an API key}" -H "Content-Type: application/json")

echo "who am I:";            curl -s "${H[@]}" "$BASE/me"; echo
echo "skills:";              curl -s "${H[@]}" "$BASE/skills" | python3 -c 'import sys,json; print([s["name"] for s in json.load(sys.stdin)])'
PROJECT=$(curl -s "${H[@]}" -X POST "$BASE/projects" -d '{"name":"Block A","location":"Pune"}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])')
echo "project: $PROJECT"
echo "upload a BOQ:";        curl -s -H "X-API-Key: $SILP_KEY" -F "project_id=$PROJECT" \
  -F "file=@$(dirname "$0")/../../data/samples/boqs/office_block_boq.csv" "$BASE/documents"; echo
echo "start a job:";         curl -s "${H[@]}" -X POST "$BASE/jobs" \
  -d "{\"project_id\":\"$PROJECT\",\"text\":\"Procure TMT bars and cement for Block A\"}" | head -c 600; echo
echo "waiting for me:";      curl -s "${H[@]}" "$BASE/approvals?mine=true"; echo
