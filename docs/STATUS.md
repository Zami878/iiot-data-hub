# Status

Last updated: 2026-12-18

## What this is

A complete **prototype** of the IIoT Data Hub (solo project). Every part of the problem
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
| M3 | Agent chat (MCP + Claude Opus 5.5) | done (PR #6 merged) |
| M4 | Prescriptions, mock CMMS, tickets with human approval | done (PR #7 merged) |
| M5 | Vision quality check | done (PR #8 merged) |
| M6 | Login and roles, threat model, runbooks, demo script | done (PR #9 merged) |
| B1 | NASA C-MAPSS RUL benchmark | done (PR #10) |
| B2 | Real-photo vision benchmark (PatchCore on VisA + MVTec) | done (PR #11) |
| S1 | Submission: clock-jump fix, daily chat cap, README, demo video | done (PRs #12–#14, release v1.0.0) |
| S2 | Alerts and Edge pages, HTTPS cloud hosting, neutral docs wording | done (PRs #15, #16) |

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

## M3 verified (2026-11-29, owner's machine)

- `mcp-server` (4 read-only tools, bearer token) and `agent` (bounded loop, allowlist, untrusted
  tool output, rate limit, redacted audit log) run in Compose; `POST /api/v1/agent/chat` via gateway.
- Dashboard: Assistant view (`#assistant`), screenshots in `docs/design/screenshots/`.
- `make check`: 162 Python tests; `make ui-check`: 20 frontend tests; `make test-integration`: 16.
- Found and fixed: an empty ANTHROPIC_API_KEY looked "configured"; nginx kept a stale gateway IP
  after the gateway was recreated (502).
- NOT yet run: `make eval-llm` (needs the owner's API key in `.env` and costs a little money).

## M4 verified (2026-11-29, owner's machine)

- `cmms` service (parts, tickets, schedules, rule table), gateway prescription/tickets/parts
  endpoints, MCP read + write tools, agent proposals with approve/reject (ADR-014).
- Dashboard Maintenance view and approval cards (screenshots in `docs/design/screenshots/`).
- `make check`: 185 Python tests; `make ui-check`: 22; `make test-integration`: 18, incl. an
  injected fault turning into an urgent prescription with stock-checked parts.
- NOT yet run against the real model: a chat that proposes a ticket and its approval (needs the
  owner's API key; covered by unit tests with a scripted model).

## M5 verified (2026-11-29, owner's machine)

- ADR-015: synthetic images + features + LightGBM (no licensed dataset, no PyTorch).
- Model vision-v1 on 1,200 unseen images: 99.8 % accuracy, 0 missed defects, 0 false alarms,
  median box IoU 0.89 (was 0.09 before keeping only the largest anomaly region).
- vision-service in Compose (simulated camera every 3 s), gateway endpoints, assistant tool
  `get_quality_summary`, dashboard Quality view.
- `make check`: Python tests pass; `make ui-check`: 23; `make test-integration`: 19.

## M6 verified (2026-11-29, owner's machine)

- ADR-016: sign-in, roles, CSRF, login rate limit, service token; approvals name the approver.
- Threat model (`docs/security/threat-model.md`), runbooks (`docs/runbooks/`), demo script (`docs/demo.md`).
- Python, 25 frontend and 20 integration tests pass (incl. auth enforcement).

## B1 verified (2026-11-30, owner's machine)

- ADR-017: the motor RUL recipe (window features + LightGBM) scored on NASA C-MAPSS, official
  test engines, mean of 3 seeds: RMSE 11.34 / 12.89 / 11.97 / 14.08 on FD001–FD004
  (`ml/benchmarks/cmapss/README.md`, with published results and caveats).
- `make check`: 217 Python tests pass (7 new for the benchmark).

## B2 verified (2026-11-30, owner's machine, CPU only)

- ADR-018: own PatchCore (WideResNet-50, CPU). Threshold set on held-out good images only.
- VisA circuit boards (CC BY 4.0), image AUROC 0.965 / 0.956 / 0.957 / 0.996 (mean 0.969);
  at the fixed threshold 58–97 % of defects caught with 0–5 % false alarms.
- MVTec AD (non-commercial, learning only): screw 0.913, metal nut 0.997, cable 0.992,
  transistor 0.999 (paper: 0.970 / 1.000 / 0.994 / 1.000).
- About 120–160 ms per image on the laptop CPU. The live vision-service still uses ADR-015
  (synthetic); serving PatchCore via ONNX is the next step.

## S1 verified (2026-12-17, owner's machine)

- Found on the live stack: after the host clock ran 5.5 h ahead and was corrected, the Feature
  Service stopped emitting windows and "latest value" queries kept returning future-dated rows,
  so the dashboard froze and injected faults never appeared (3 integration tests failed).
  Fixed: the engine restarts a device's window on a backward clock jump, and queries ignore rows
  more than 60 s in the future. New integration test; runbook entries.
- InfluxDB would not start after an unclean shutdown (28 empty files); recovered without data
  loss by deleting only the empty files (runbook entry).
- Assistant: daily cap on chats (`AGENT_MAX_CHATS_PER_DAY`, default 200), kept across restarts.
- `make check`: 232 Python tests; `make ui-check`: 25; `make test-integration`: 21, all passing.
- `make demo-video` records the demo from the live stack (captions, title cards, waits cut).

## S2 verified (2026-12-17/18)

- Live at https://172-198-164-178.sslip.io (Azure VM, `make up CLOUD=1`, Caddy with an automatic
  Let's Encrypt certificate; see `docs/deploy-cloud.md`). The API answers 401 without sign-in.
- The hosted assistant has a model configured (agent `/readyz`: `llm_configured: true`).
- Dashboard: new Alerts page and Edge page (device and protocol health).
- CI green on `main` after PR #16.
- The v1.0.0 demo video was recorded before the Alerts and Edge pages existed.

## Remaining (stretch goals from ADR-008, in order)

Grafana dashboards → broker TLS and OPC UA certificate security → Kubernetes manifests on kind →
OpenTelemetry tracing → signed images and SBOM → load test.
Also open: run `make eval-llm` with the owner's API key; the owner's design feedback.

## Resolved

- Repo: personal GitHub (private). Ownership: the whole system, solo.
- Edge platform: our own (ADR-003). Depth: prototype (ADR-008).
- Protocol libraries: pymodbus + asyncua (ADR-009).

## Known limitations (accepted for the prototype)

- OPC UA security mode None, Modbus unauthenticated; both internal-only (ADR-009).
- No TLS on MQTT (stretch goal).
- The Device Layer's buffer is in memory: data is kept through database outages, not through a
  Device Layer restart.

## Open questions (later milestones)
