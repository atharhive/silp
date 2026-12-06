# Silp

The procurement teammate your whole site crew shares.

Silp is an autonomous procurement agent for construction sites. It takes a plain-English job, plans it, runs specialist agents (BOM extraction, vendor discovery, RFQs, bid leveling, lead-time risk), and asks the right person for approval before anything irreversible. It is named after *Shilpa Shastra*, India's ancient science of building.

Built for the Kaya AI Grand Challenge, Track 01.

> **Status:** under construction. See [SILP_PRD.md](SILP_PRD.md) for the full spec and
> [CHANGELOG.md](CHANGELOG.md) for progress. Sections below are filled in as milestones land.

## Development

Requires [uv](https://docs.astral.sh/uv/) (installs Python 3.12 for you).

```sh
uv sync
make lint type test
```

## Run it

```sh
cp .env.example .env
make migrate
make create-admin NAME=Root   # prints an API key once
make api                      # REST at :8000/api/v1, docs at /docs, MCP at /mcp
make worker                   # executes jobs (separate terminal)
```

REST, MCP (for agents such as Amber) and Telegram are described in
[docs/interfaces.md](docs/interfaces.md) and [docs/amber-integration.md](docs/amber-integration.md).

## Acknowledgements

- [Hermes Agent](https://hermes-agent.nousresearch.com/) by Nous Research (MIT): inspiration and an optional engine for the Skill Forge.

## License

MIT. See [LICENSE](LICENSE).
