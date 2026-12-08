# Demo video script

Narration for `silp-demo.mp4` (about 5 minutes). Timestamps are where each scene starts in the final cut, so a voice can be recorded straight over the video. The same lines are burned in as captions. Source of truth: `narration.json`.

| Time | Scene | Say |
|---|---|---|
| 0:00 | The problem | Building a site means buying hundreds of things, and today that happens in chat groups, calls and spreadsheets. Nobody can say which quote is really cheapest once tax and freight are in, and a late delivery shows up on the day. |
| 0:18 | Title | This is Silp, a procurement teammate. It reads your bill of quantities, finds vendors, asks for quotes, compares the bids and flags delays. It stops to ask a person whenever money or risk is involved. Built for the Kaya A I Grand Challenge, Track One. |
| 0:37 | Overview (live app) | This is the real product, live at silp dot releases dot fun, on a real model. A project, its files, and everything that needs attention in one place. |
| 0:50 | Give it a job | Let's give it a job in plain English. Read the B O Q, find steel and cement vendors in Baner, and send the quote request. A language model turns that into a plan in seconds. |
| 1:06 | The plan runs | The plan is a graph of small tasks, and each one runs a specialist skill. Open the first step, and every line of the bill of quantities is traced back to its row in the source file. |
| 1:22 | Approve the RFQ | Sending the request is irreversible, so Silp stops and asks. The project manager sees what will be sent and to whom, and approves with one click. |
| 1:34 | Upload quotes, ask for the comparison | Later the vendors reply. We upload their three quotes and ask for the comparison, the delay check and the purchase order in one request. The planner sees the new files, and builds a fresh plan: read each quote, compare, check lead times, draft the order. |
| 2:01 | Bid comparison | Silp compares them on landed cost, with tax and freight included. Two vendors skipped lines. Those show as gaps, never as zero. The only complete bid is recommended, and every number links back to its source, with a confidence score. |
| 2:19 | Approve the PO | The purchase order goes to the project manager first, then to finance, in order, because of its size. Silp issues nothing until both say yes. |
| 2:30 | Ask for a new skill | Now my favourite part. Say Silp has no skill for a job, like turning a rebar schedule into steel weights. We ask for one. A real model writes the skill, its schemas and its tests. A static scan refuses anything dangerous: no files, no network, no eval. Then the tests run in a sandbox: a locked-down container with no network when Docker is available, and the page says so when it is not. |
| 3:02 | Review and activate the skill | Its tests passed, and the author's own risk notes are listed for review. But nothing is active yet. An admin reads the code, the scan and the tests, and only then approves. Silp grows, and a person stays in control. |
| 3:19 | How it is built | Under the hood, the web app, Telegram, the A P I and M C P are doors into one core with one permission layer. A planner builds the task graph, an executor runs each skill, and a trust layer checks citations, grounding and confidence before anything moves on. Every step is written to an append-only event log. |
| 3:44 | Durable by design | That log is why it survives crashes. Kill the worker in the middle of a job, and the lease expires. Another worker picks up the same step, and an idempotency key stops the email from going out twice. This is covered by a test. |
| 4:04 | Runs in your own cloud | And it can run entirely inside your firm. Your database, your Docker sandbox, and an offline profile that sends every model call to a local Ollama server, so nothing has to leave your network. The offline path is built and tested; we have not benchmarked its speed yet. |
| 4:25 | Works with any agent | Other agents, like Amber, call the same abilities over M C P. Telegram is built and tested as well. Add a bot token, and your site team can approve from their phone. |
| 4:39 | Proof | Four hundred automated tests. Ninety six percent coverage. An evaluation where the deterministic skills score perfectly on synthetic data. And a full job on a real model costs under one rupee. Silp. The procurement teammate your whole site crew shares. |

Spoken spellings are deliberate: "B O Q", "A I", "silp dot releases dot fun".
