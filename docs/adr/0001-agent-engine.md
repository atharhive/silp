# ADR 0001: Agent engine

Status: accepted

## Context

Silp needs a planner, executor, policy layer and skills that a team can trust with money. It also needs open-ended agentic work in one place: the Skill Forge, which writes new skills.

## Decision

- The planner, executor, policy engine, trust layer, skills and channels are written from scratch in this repo.
- An `EngineAdapter` interface covers open-ended agentic work. `NativeEngine` is the default: Silp's own tool-calling loop through the Model Router.
- `HermesEngine` (Hermes Agent by Nous Research, MIT) is optional behind `SILP_ENGINE=hermes`. It runs as a subprocess inside the sandbox to author a skill. Silp then validates and tests that output like any other generated skill. The CLI flags must be confirmed against the current Hermes docs before implementing it.
- Invented skills use the agentskills.io `SKILL.md` format so other agents can load them.

## Consequences

The core is fully ours and testable with fakes. Hermes is credited in the README and can be removed without touching the core.
