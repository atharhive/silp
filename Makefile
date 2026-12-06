.PHONY: sync lint fmt type test cov schemas migrate create-admin api worker bot mcp web-install web-dev web-build web-test web-lint web-e2e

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

# Command Center (apps/web). Needs Node 22 and pnpm.
web-install:
	cd apps/web && pnpm install --frozen-lockfile

web-dev:
	cd apps/web && pnpm dev

web-build:
	cd apps/web && pnpm build

web-test:
	cd apps/web && pnpm test

web-lint:
	cd apps/web && pnpm lint && pnpm typecheck

# Browser tests: builds the app, starts a fresh seeded Silp, drives it in Chromium.
# First time: cd apps/web && pnpm exec playwright install chromium
web-e2e: web-build
	cd apps/web && pnpm e2e

# Eval: deterministic skill paths, no model needed. `make eval SPLIT=dev` for the tuning set.
SPLIT ?= heldout
eval:
	PYTHONPATH=packages:apps:examples:. uv run python -m evals.run --split $(SPLIT)

.PHONY: eval
