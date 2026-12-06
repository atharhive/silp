# ADR 0005: Design skills for the web app

Status: accepted

## Context

PRD section 18.0 asks for two frontend design skills (taste-skill, unslop), each read in full
before it is installed and pinned to a commit. The web app is a dense operations tool, not a
marketing site.

## Decision

Both were cloned into a scratch folder and read before anything was copied.

| Skill | Pinned commit | Licence | What we kept |
|---|---|---|---|
| unslop (heydamir/unslop) | `8091f22aaf303843caf45528541f746b4767e3de` | CC BY 4.0 | `SKILL.md`, `references/` (without the example images), `scripts/`, `LICENSE` |
| design-taste-frontend (Leonxlnx/taste-skill 2.5.1) | `952435f63acece7d2fcb4b4d3c1786c1c43603e0` | MIT | `SKILL.md` and `LICENSE` only |

Both live in `.agents/skills/`, which Claude Code does not load by itself.

- **unslop** has no hooks and runs nothing at install time. We use its audit passes (spacing,
  colour, icons, copy, type, layout, details) on every page and record one report each in
  `docs/design/audits/`. Credit is in the README's acknowledgements, as CC BY 4.0 requires.
- **taste-skill** is written for company and marketing sites (heroes, photographs, shader
  scenes, "one section per screen"). Most of it does not apply to a table-heavy dashboard. Its
  front matter also registers a `Stop` hook that runs a Node gate script every time a session
  ends. We did not install it as a skill and did not copy its scripts, so that hook cannot run.
  What we take from it is the intent, applied by hand: one system, equal edges, plain copy,
  real data instead of placeholders, no decoration that does not communicate state.

## Consequences

- The design rules that bind us are in `docs/design.md` and the tokens, not in a skill.
- Updating a skill means reading the new `SKILL.md` again and changing the pinned commit here.
- Image links in `.agents/skills/unslop/references/refs.md` point at files we left out.
