.PHONY: sync lint fmt type test cov schemas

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
