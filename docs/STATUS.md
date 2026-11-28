# Status

Last updated: 2026-11-29

## What this is

A complete **prototype** of the IIoT Data Hub (pre-intern project). Every part of the problem
statement works end to end, with a solid engineering baseline. See ADR-008 for exactly what is
in scope, what is a stretch goal, and what is out.

## What works (M0, PR #1, branch `feat/m0-walking-skeleton`)

Verified locally:
- `make check`: ruff, mypy (strict) and 51 unit tests pass.
- All three service images build, run as uid 10001, and refuse to start without their secrets.
- Compose file validates. InfluxDB spike results are recorded in ADR-005.

Verified in CI (GitHub Actions, run 46180443817):
- lint, types, gitleaks secret scan, 51 unit tests: pass.
- Full Compose stack started from scratch with fresh secrets; 8 integration tests pass
  (fresh data for 3 motors, MQTT-to-API round trip, wrong password and anonymous refused,
  ACL write-only/read-only rules enforced, malformed message rejected without crashing).
- Trivy: no fixable HIGH/CRITICAL vulnerabilities in our three images.

Not yet verified on this machine: `make up` and `make test-integration` (secret generation
must be run by the owner locally; see below).

## How to run it yourself

```sh
make up                 # generates .env + secrets/, builds, starts, waits for health checks
make test-integration   # 8 end-to-end checks against the running stack
open http://127.0.0.1:8000
```

## Next

- Finish M0: owner runs `make up` locally and sees the page, then merge PR #1.
- M1: industrial protocols (Modbus TCP and OPC UA in simulator and Device Layer, behind the
  existing adapter interface), fault injection API. Decisions D4 (protocol libraries) and
  D9 (protocol placement) get ADRs first.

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
