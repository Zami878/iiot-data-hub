# One entry point for humans and CI (ADR-006): CI calls these same targets.
COMPOSE := docker compose -f deploy/compose/compose.yaml --env-file .env

.PHONY: help sync lint fmt typecheck test check contracts env up down logs ps test-integration

help: ## List targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-18s %s\n", $$1, $$2}'

sync: ## Install all dependencies from the lock file
	uv sync --locked

lint: ## Lint and check formatting
	uv run ruff check .
	uv run ruff format --check .

fmt: ## Auto-fix lint issues and format code
	uv run ruff check --fix .
	uv run ruff format .

typecheck: ## Static type checks
	uv run mypy libs services

test: ## Unit tests (no containers needed)
	uv run pytest

check: lint typecheck test ## Everything CI runs before containers

contracts: ## Regenerate JSON Schemas in /contracts from the code
	uv run python -m iiot_common.contracts contracts
