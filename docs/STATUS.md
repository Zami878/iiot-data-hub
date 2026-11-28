# Status

Last updated: 2026-11-29

## What this is

A complete **prototype** of the IIoT Data Hub (pre-intern project). Every part of the problem
statement works end to end, with a solid engineering baseline. See ADR-008 for exactly what is
in scope, what is a stretch goal, and what is out.

## Milestones

| | Milestone | State |
|---|---|---|
| M0 | Walking skeleton | done (PR #1 merged) |
| M1 | Industrial protocols + fault injection | done (PR #2 merged) |
| M2a | Feature pipeline (readings → features over MQTT) | done (PR #3 merged) |
| M2b | Training pipeline + ML service (anomaly, fault, severity, RUL, health) | done (PR #4 merged) |
| M2c | React dashboard | done (PR #5 merged); owner design feedback pending |
| M3 | Agent chat (MCP + Claude Opus 5.5) | in progress on `feat/m3-agent` |
| M3–M6 | Agent chat, prescriptions/tickets, vision, polish | planned (ADR-008) |

## What works (verified 2026-11-29 on the owner's machine)

- `make up`: 8 containers healthy; motor-1 over MQTT, motor-2 over Modbus TCP, motor-3 over OPC UA.
- `make check`: ruff, mypy (strict, 48 files), 98 unit + contract tests pass.
- `make test-integration`: 11 end-to-end tests pass, including fault injection through Modbus
  into the API and broker ACL enforcement.
- Manual recovery check: with the simulator stopped, Device Layer readiness went to 503
  (Modbus and OPC UA disconnected) and all values were marked stale; after restart it reconnected
  by itself in 18 s and values were fresh again.

## M2a verified (2026-11-29, owner's machine)

- `make check`: 113 unit + contract tests; mypy strict on 60 files.
- `make test-integration`: 12 tests, incl. feature vectors for all three motors over MQTT.
- Each service has its own MQTT login; ACLs grant only its own topics (ADR-011).

## M2b verified (2026-11-29, owner's machine)

- Model v1 on held-out episodes: fault macro-F1 0.937, severity MAE 0.036, RUL median error
  0.30 h, anomaly AUC 0.89 (`ml/models/v1/model_card.json`).
- `make test-integration`: 15 tests, incl. injected bearing wear on the Modbus motor diagnosed by
  the live model (bearing_wear, health < 70, RUL present, top factors).
- Known model quirk: for bearing wear, current statistics appear among the top factors although the
  simulator's bearing fault doesn't change current; vibration dominates. Revisit with more varied
  training data.

## M2c verified (2026-11-29, owner's machine)

- Dashboard at http://127.0.0.1:8080: light and dark, desktop and phone screenshots in
  `docs/design/screenshots/` (taken with Playwright from the live stack).
- `make ui-check`: lint, types, 17 tests, build (86.5 KB gzipped). `make check`: 136 Python tests.
- `make test-integration`: 15 tests; the overview lists exactly the registered plant motors.
- Found and fixed while looking at the live dashboard: charts measured their width before data
  existed (fixed width); a healthy motor flickered to "watch" on 50 % guesses (fault decision
  threshold 0.6, ADR-010 amendment); status colours failed the colour-blind check (re-chosen and
  validated, `frontend/src/styles/tokens.css`).

## M3 in progress (branch `feat/m3-agent`, not pushed yet)

Done: ADR-013 (owner chose Claude Opus 5.5); `mcp-server` (4 read-only tools, bearer token,
tested over real HTTP); `agent` service (bounded loop, tool allowlist, untrusted-output labels,
rate limit, redacted audit log, 503 without API key). 159 Python tests pass.

Left for M3:
1. Compose: add mcp-server and agent services, `ANTHROPIC_API_KEY` (owner adds it to .env) and
   `AGENT_MCP_TOKEN` to `.env.example`; CI image scans for both.
2. API gateway: `POST /api/v1/agent/chat` proxy to the agent service.
3. Dashboard: Assistant view (chat, suggested questions, tools used per answer).
4. LLM eval set in `tests/llm_evals` (opt-in `make eval-llm`; costs money: ask owner first).
5. Integration tests, screenshots, README/STATUS, PR.

Later: M4 prescriptions + tickets (write tools with approval), M5 vision, M6 polish.

Feature service (windowed features), ML service (anomaly, fault class, RUL, health score),
training pipeline, React dashboard. Decisions first: D8 (ML stack), D12 (frontend), and
whether the Persister/event-driven split from ADR-007 lands now.

## Resolved

- Repo: personal GitHub (private). Ownership: the whole system, solo.
- Edge platform: our own (ADR-003). Depth: prototype (ADR-008).
- Protocol libraries: pymodbus + asyncua (ADR-009).

## Known limitations (accepted for the prototype)

- OPC UA security mode None, Modbus unauthenticated; both internal-only (ADR-009).
- No TLS on MQTT, no API login yet (M6 / stretch).
- The Device Layer's buffer is in memory: data is kept through database outages, not through a
  Device Layer restart.

## Open questions (later milestones)

- LLM: hosted API (needs a key and small budget) or local model? Decide before M3 (D11).
- Vision dataset license (MVTec AD is non-commercial). Decide before M5 (D10).
