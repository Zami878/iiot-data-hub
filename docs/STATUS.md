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
| M1 | Industrial protocols + fault injection | done on branch `feat/m1-industrial-protocols`, PR open |
| M2 | Features + ML + React dashboard | next |
| M3–M6 | Agent chat, prescriptions/tickets, vision, polish | planned (ADR-008) |

## What works (verified 2026-11-29 on the owner's machine)

- `make up`: 8 containers healthy; motor-1 over MQTT, motor-2 over Modbus TCP, motor-3 over OPC UA.
- `make check`: ruff, mypy (strict, 48 files), 98 unit + contract tests pass.
- `make test-integration`: 11 end-to-end tests pass, including fault injection through Modbus
  into the API and broker ACL enforcement.
- Manual recovery check: with the simulator stopped, Device Layer readiness went to 503
  (Modbus and OPC UA disconnected) and all values were marked stale; after restart it reconnected
  by itself in 18 s and values were fresh again.

## Next: M2 (predictive analytics)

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
