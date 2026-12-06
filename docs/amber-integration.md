# Using Silp from Amber (or any agent) over MCP

Silp exposes the same capabilities as tools over the Model Context Protocol, so an agent such
as Kaya's Amber can run a procurement job without a custom integration.

## Connect

Create a key with the `service` role (an admin does this: `POST /api/v1/admin/users` with
`"role": "service", "issue_key": true`). Then point an MCP client at the endpoint and send the
key with every request.

```json
{
  "mcpServers": {
    "silp": {
      "type": "http",
      "url": "https://silp.example.com/mcp",
      "headers": { "X-API-Key": "silp_..." }
    }
  }
}
```

For a local agent, run it over stdio instead: `SILP_API_KEY=silp_... make mcp`.

Behind a reverse proxy, set `SILP_ALLOWED_HOSTS=silp.example.com`; the MCP transport refuses
any `Host` header it was not told about.

## Tools

| Tool | What it does |
|---|---|
| `silp.create_project` | Create a project |
| `silp.start_job` | Plain English in, job id and plan out |
| `silp.get_job` | Status, tasks, approvals and each finished task's envelope |
| `silp.extract_bom` | Read a bill of materials from an uploaded document id or pasted text |
| `silp.discover_vendors` | Vendors for a category near a location, with evidence |
| `silp.level_bids` | Compare a job's parsed quotes on landed cost, lead time and scope |
| `silp.assess_leadtime_risk` | Check quoted lead times against the date the material is needed |
| `silp.ask` | Ask about a job's status; answers cite event ids |
| `silp.request_action` | Ask for `send_rfq` or `issue_po`. **Never executes**: returns approval ids |
| `silp.get_approval` | The status of one approval |
| `silp.list_skills` | Registered skills with their input and output schemas |

Resources: `silp://projects/{id}`, `silp://jobs/{id}/events`, `silp://artifacts/{id}`,
`silp://schemas/envelope`, `silp://schemas/skills/{name}`.

## What Amber cannot do

Amber has the `service` role. It cannot approve anything, and there is no tool that sends an
RFQ or issues a PO. `silp.request_action` opens the approval steps and returns their ids.
People decide them in the web app, on Telegram, or through the API: a project manager up to
₹5 lakh, finance up to ₹50 lakh, an admin above that. A first PO to a new vendor needs the
project manager whatever the amount, then finance if the amount is above the PM limit. Every attempt by Amber to decide is refused with
`403`, and refused attempts are recorded.

## Every result is an envelope with sources

Each tool returns a `SilpEnvelope`. Claims point at values in `data` by JSON path and each cites
its evidence (a document and row, an event id, or a calculation with its inputs). An illustrative,
abridged bid-levelling result (field values simplified):

```json
{
  "skill": "bid_leveler",
  "status": "ok",
  "confidence": 0.93,
  "data": {
    "comparison": {
      "recommendation": { "vendor_id": "sample-city-supply", "rationale": "Only complete bid..." },
      "totals": { "sample-city-supply": 3142146.0 },
      "scope_gaps": { "sample-acme-steel": ["L4"], "sample-budget-bars": ["L2", "L4"] }
    }
  },
  "claims": [
    { "path": "$.comparison.totals.sample-city-supply",
      "text": "City Supply landed total ₹31,42,146",
      "citation_ids": ["c1"] }
  ],
  "citations": [
    { "id": "c1", "kind": "calculation", "ref": "landed/sample-city-supply",
      "snippet": "sum of unit price x quantity + GST + freight per line" }
  ]
}
```

Low confidence or a missing source produces `"status": "needs_human"` with a question, never a
silent guess.

## Try it

`examples/amber_client` is a small agent that does exactly this against a running server:

```sh
PYTHONPATH=examples:packages:apps uv run python -m amber_client \
  --url http://127.0.0.1:8000/mcp --key silp_SERVICE_KEY --project PROJECT_ID \
  "Procure TMT bars, cement, binding wire and sand for Block A"
```

It starts the job, waits while people approve things, requests the PO, and prints what it
found. The end-to-end test `tests/e2e/test_amber_flow.py` runs the same client against the
real API, MCP server and a worker.
