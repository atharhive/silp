# Demo script (5 minutes)

Record it from a running instance with **real models** (`SILP_MODEL_PROFILE=cloud`, a valid
`OPENROUTER_API_KEY`). The fake model used in tests must not appear in the recording.

## Before you record

1. `make migrate && python scripts/seed_demo.py` (prints the admin key once). Log in with it.
2. Start `make api` and `make worker`. `SILP_SIM_MODE=true` so the Time machine page works.
3. For the Telegram scenes: `TELEGRAM_BOT_TOKEN`, link Ravi (site engineer), the PM and Finance
   with one-time codes (Team page or `POST /api/v1/admin/telegram/link-code`).
4. Open the mail outbox folder (`SILP_OUTBOX_DIR`) in a terminal or file view: RFQs land there.
   There is no SMTP and no Mailpit in this build.
5. Have the Docker image `python:3.12-alpine` pulled so the Forge shows "Container sandbox".

## Scenes

| Time | Scene | Do | Say |
|---|---|---|---|
| 0:00 | Hook | Overview page | "Construction procurement runs on WhatsApp and Excel. Meet Silp." |
| 0:25 | The job | Ravi sends: *Need 40 MT Fe500D TMT and 800 bags OPC 53 cement at Block A, Pune, by 20 Dec.* Switch to Jobs, open the job | "It plans the work as a graph of tasks." |
| 1:00 | Specialists | Open BOM task: citations. Vendor discovery: source links. RFQ approval appears on the PM's Telegram; tap Approve. Show the outbox | "Nothing goes out without a person." |
| 1:50 | Time machine | Time machine page, 1440x. Replies arrive; quotes parse | "Weeks pass in seconds." |
| 2:30 | Levelling and risk | Bids page: landed cost with GST and freight, a scope gap, a critical lead time, confidence. Approve the PO as Finance (above the PM limit) | "Every number is cited." |
| 3:10 | Resilience | `kill -9` the worker process, restart `make worker`. Timeline continues, no second email in the outbox | "Same step, no duplicate." |
| 3:40 | It invents a tool | Inventions page, "Ask for a new skill": *Convert this rebar schedule into bar bending weights.* Open the result: scan clean, 3/3 tests in the sandbox, risk notes. Approve as admin. Run it | "It wrote it, tested it, and waited for me." |
| 4:20 | Amber | `PYTHONPATH=examples python -m amber_client --url https://HOST/mcp --key silp_... --project ID "text"` (a `service` key) | "Any agent can call Silp." |
| 4:45 | Proof | README accuracy table, `evals/reports` | "Built on Shilpa Shastra, for the sites of today." |

## What is real and what is not

- The seed loads sample vendors (clearly labelled `Sample -`) and quotes through the real upload
  path. Vendor replies in the Time machine are the sample quotes.
- The seed stops at the PO approval so you can approve it on camera.
- If no model key is set, the Forge's "Ask for a new skill" answers that no model is configured.
  The reference skill (`bar_bending_weights`) is already waiting in the gallery from the seed, so
  scene 3:40 can start from "Open it, review, approve" without the model.
- Costs are shown only when real model calls were made.
