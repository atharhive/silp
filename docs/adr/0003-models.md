# ADR 0003: Model routing and model choices

Status: accepted

## Context

The PRD (section 12) calls for a LiteLLM-based `ModelRouter` with a cloud profile (OpenRouter) and an offline profile (Ollama). The target VPS has about 2 GB of RAM, and the whole stack should stay near 1.2 GB. Section 0 of the PRD says to pick the simplest safe option and record it.

## Decision

**Router.** `ModelRouter` talks to providers over the OpenAI-compatible `/chat/completions` API using `httpx`. OpenRouter and Ollama both speak it, so one small client covers both profiles. LiteLLM is not used.

- LiteLLM brings a large dependency tree and import cost for features Silp does not need: Silp calls two providers.
- OpenRouter returns the actual cost of each call (`usage.cost`) when asked, so cost tracking is measured, not estimated from a price table. Local Ollama calls cost 0.
- The router keeps the behaviours the PRD asks for: per-role models, usage and cost recorded for every call, per-task and per-job budgets, retry with backoff on transient errors, and structured output with one repair and one retry before handing off to a human.
- If a provider outside this API family is needed later, add a client implementing the `LLMClient` protocol. The router does not change.

**Cloud profile (checked against the live OpenRouter model list, prices per million input/output tokens):**

| Role | Model | Price | Why |
|---|---|---|---|
| planner | `anthropic/claude-sonnet-5.5` | $2 / $10 | Strong reasoning for task graphs; supports structured outputs |
| extractor | `anthropic/claude-haiku-5.5` | $0.10 / $0.50 | Fast and cheap for BOM and quote parsing; supports structured outputs |
| forge | `anthropic/claude-sonnet-5.5` | $2 / $10 | Writes and repairs skill code |

Both models list `structured_outputs` among their supported parameters. Model IDs live in `config/models.yaml`, not in code.

**Offline profile.** Ollama with `qwen2.5:14b-instruct` (planner), `qwen2.5:7b-instruct` (extractor) and `qwen2.5-coder:14b` (forge), as in the PRD. Silp never installs Ollama or pulls models. It detects a running Ollama, reports which configured models are missing, and prints the `ollama pull` command for the user to run. A socket guard enforces that offline mode only connects to the allowlisted Ollama host.

**Currency.** `fx_inr_per_usd` in `config/models.yaml` is a placeholder to be set to the current rate; reported rupee costs are only as accurate as that number.

## Consequences

Fewer dependencies and measured costs. Switching a role to another model is a one-line config change. Offline numbers must be measured on real hardware before they are published (PRD section 22).
