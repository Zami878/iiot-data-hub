# One entry point for humans and CI (ADR-006): CI calls these same targets.
COMPOSE := docker compose -f deploy/compose/compose.yaml $(if $(CLOUD),-f deploy/cloud/compose.cloud.yaml) --env-file .env

.PHONY: help sync lint fmt typecheck test check ui-check ui-dev screenshots contracts env up down clean logs ps fault repair train demo-video eval-llm test-integration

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
	uv run mypy libs services ml tests

test: ## Unit tests (no containers needed)
	uv run pytest

check: lint typecheck test ## Everything CI runs before containers (Python)

ui-check: ## Dashboard lint, types, tests and build
	cd frontend && npm ci --no-audit --no-fund && npm run lint && npm run typecheck && npm test && npm run build

ui-dev: ## Dashboard dev server with hot reload on http://127.0.0.1:5173 (needs make up)
	cd frontend && npm run dev

screenshots: ## Screenshots of the running dashboard (light/dark, desktop/phone) into docs/design
	cd frontend && node scripts/screenshot.mjs

contracts: ## Regenerate JSON Schemas in /contracts from the code
	uv run python -m iiot_common.contracts contracts

env: ## Generate .env and secrets/ with random credentials (never overwrites)
	@# Only the password hasher is needed here, not the whole project (no PyTorch on a fresh clone)
	uv run --no-project --with 'argon2-cffi>=25.1' python scripts/gen_env.py

up: env ## Build and start the whole stack, wait until every service is healthy
	@# Regenerate broker logins first; HUP makes a running Mosquitto re-read passwords and ACLs
	@# (a long-running broker would otherwise keep old credentials and refuse new services).
	$(COMPOSE) up --detach --wait mqtt-auth mosquitto
	$(COMPOSE) kill --signal HUP mosquitto
	$(COMPOSE) up --detach --build --wait --wait-timeout 180
	@printf '\nStack is up:  dashboard http://127.0.0.1:8080   API docs http://127.0.0.1:8000/docs\n'

down: ## Stop the stack (keeps data volumes)
	$(COMPOSE) down

clean: ## Stop the stack and delete its data volumes
	$(COMPOSE) down --volumes

logs: ## Follow logs of all services
	$(COMPOSE) logs --follow --tail 50

ps: ## Show service status
	$(COMPOSE) ps

MOTOR ?= motor-2
FAULT ?= bearing_wear
SEVERITY ?= 1.0
RAMP ?= 120
SIM_TOKEN = $$(grep '^SIM_CONTROL_TOKEN=' .env | cut -d= -f2)

fault: ## Inject a fault, e.g. make fault MOTOR=motor-3 FAULT=overheating RAMP=60
	@curl -fsS -X POST http://127.0.0.1:8002/faults \
	  -H "Authorization: Bearer $(SIM_TOKEN)" -H 'Content-Type: application/json' \
	  -d '{"device_id":"$(MOTOR)","type":"$(FAULT)","severity":$(SEVERITY),"ramp_s":$(RAMP)}'; echo

repair: ## Clear the fault on a motor, e.g. make repair MOTOR=motor-3
	@curl -fsS -X DELETE http://127.0.0.1:8002/faults/$(MOTOR) -H "Authorization: Bearer $(SIM_TOKEN)"; echo

train: ## Retrain the models from simulated episodes, e.g. make train VERSION=v2
	uv run ml-train --episodes 400 --seed 7 --version $(or $(VERSION),v1)

benchmark-cmapss: ## RUL benchmark on NASA C-MAPSS turbofan data (downloads 12 MB once)
	uv run ml-cmapss

benchmark-vision: ## PatchCore on real VisA circuit-board photos (downloads 1.9 GB once, CPU ~30 min)
	scripts/fetch_visa.sh data/visa
	uv run ml-patchcore visa

benchmark-mvtec: ## PatchCore on MVTec AD screw/metal_nut/cable/transistor (download by hand: ADR-018)
	uv run ml-patchcore mvtec --root data/mvtec

demo-video: ## Record the demo video from the running stack into docs/demo-video/ (needs make up)
	./scripts/make-demo-video.sh

eval-llm: ## LLM evals against the running stack (COSTS MONEY: calls Claude, ~6 questions)
	uv run --env-file .env pytest -m llm_eval tests/llm_evals -v

test-integration: ## Integration tests against the running stack (make up first)
	uv run --env-file .env pytest -m integration tests/integration -v
