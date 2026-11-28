# Status

Last updated: 2026-11-29

## What this is

A complete **prototype** of the IIoT Data Hub (pre-intern project). Every part of the problem
statement works end to end, with a solid engineering baseline. See ADR-008 for exactly what is
in scope, what is a stretch goal, and what is out.

## What works

Nothing runs yet. The repo (private, github.com/Zami878/iiot-data-hub) holds the project guide,
the reference diagram and ADRs 001–008.

## Next: M0 (walking skeleton)

Goal: `make up` → simulator publishes 3 motors on MQTT → Device Layer writes to InfluxDB →
API serves latest values → web page shows them live. CI green.

1. uv workspace skeleton, ruff, mypy, pytest, pre-commit (gitleaks).
2. `libs/common`: canonical reading model, exported to `/contracts` as JSON Schema; tests.
3. CI workflow on GitHub Actions: lint, types, tests.
4. InfluxDB 3 Core spike: 7 days of data, 7-day query (ADR-005).
5. Simulator: signal model and MQTT publisher; tests.
6. Mosquitto with password authentication and ACLs; Compose file.
7. Device Layer: consume, validate, write; unit and integration tests.
8. API: latest readings, `/healthz`, `/readyz`; tests.
9. Minimal web page.
10. Makefile (`up`, `down`, `test`, `lint`), Compose smoke test and Trivy scan in CI.
11. README quickstart.

## Resolved

- Repo: personal GitHub, private.
- Ownership: the whole system, solo.
- Edge platform: no specific product required; we build our own (ADR-003).
- Depth: prototype (ADR-008).

## Open questions (later milestones)

- LLM: hosted API (needs a key and small budget) or local model? Decide before M3 (D11).
- Vision dataset license (MVTec AD is non-commercial). Decide before M5 (D10).

## Decisions pending

D4, D6–D12, D15, D16, each raised when its milestone starts.
