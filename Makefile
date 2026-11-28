# One entry point for humans and CI (ADR-006): CI calls these same targets.
COMPOSE := docker compose -f deploy/compose/compose.yaml --env-file .env

.PHONY: help sync lint fmt typecheck test check contracts env up down clean logs ps test-integration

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
	uv run mypy libs services tests

test: ## Unit tests (no containers needed)
	uv run pytest

check: lint typecheck test ## Everything CI runs before containers

contracts: ## Regenerate JSON Schemas in /contracts from the code
	uv run python -m iiot_common.contracts contracts

env: ## Generate .env and secrets/ with random credentials (never overwrites)
	python3 scripts/gen_env.py

up: env ## Build and start the whole stack, wait until every service is healthy
	$(COMPOSE) up --detach --build --wait --wait-timeout 180
	@printf '\nStack is up:  page http://127.0.0.1:8000   API docs http://127.0.0.1:8000/docs\n'

down: ## Stop the stack (keeps data volumes)
	$(COMPOSE) down

clean: ## Stop the stack and delete its data volumes
	$(COMPOSE) down --volumes

logs: ## Follow logs of all services
	$(COMPOSE) logs --follow --tail 50

ps: ## Show service status
	$(COMPOSE) ps

test-integration: ## Integration tests against the running stack (make up first)
	uv run --env-file .env pytest -m integration tests/integration -v
