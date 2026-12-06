.PHONY: sync lint fmt type test cov schemas migrate create-admin api worker bot mcp

sync:
	uv sync

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff format .
	uv run ruff check --fix .

type:
	uv run mypy

test:
	uv run pytest

cov:
	uv run pytest --cov --cov-report=term-missing

schemas:
	PYTHONPATH=packages uv run python -m silp_schemas.export

# Run the processes (see docs/interfaces.md). Settings come from the environment, or .env if present.
RUN = set -a; [ -f .env ] && . ./.env; set +a; PYTHONPATH=packages:apps:examples uv run python -m

migrate:
	@$(RUN) silp_services migrate

create-admin:
	@$(RUN) silp_services create-admin "$(NAME)"

api:
	@$(RUN) silp_api

worker:
	@$(RUN) silp_worker

bot:
	@$(RUN) silp_bot

mcp:
	@$(RUN) silp_mcp
