# Status

Last updated: 2026-11-29

## What works

Nothing runs yet. The repo holds the project guide, the reference diagram and ADRs 001–007.

## Next

M0 (walking skeleton). Task list:
1. Repo hygiene: pre-commit (ruff, gitleaks), `.editorconfig`.
2. uv workspace skeleton; `libs/common` with the canonical reading model, exported to `/contracts` as JSON Schema; tests.
3. CI workflow: lint, types, unit tests (GitHub Actions).
4. InfluxDB 3 Core verification spike (ADR-005).
5. Simulator: signal model and MQTT publisher; unit tests.
6. Mosquitto with password authentication and ACLs; Compose; ACL tests.
7. Device Layer: consume, validate, write to InfluxDB; unit and integration tests.
8. API: latest readings, health and readiness endpoints; tests.
9. Minimal web page (throwaway until D12).
10. Makefile targets, Compose smoke test in CI, image builds, Trivy scan, non-root containers.
11. README quickstart.

## Assumptions in force (confirm with mentor; each can change cheaply now)

| # | Assumption | If wrong |
|---|---|---|
| A1 | You own the whole system, built solo; boundaries stay clean in case a slice is assigned | Re-prioritise milestones |
| A2 | "Edge platform" in the brief does not mean a specific product | New ADR superseding ADR-003, before M2 |
| A3 | We build independently of the team's existing Phase 1 demo | Align contracts with theirs |
| A4 | Repo will live on GitHub; visibility undecided, so no remote created yet | Translate CI (ADR-006) |
| A5 | No license file (internal project, all rights reserved) | Add one |
| A6 | Event-driven data path instead of REST chain (ADR-007) | Supersede ADR-007 |

## Open questions (later milestones)

- Staging target: a company cluster or a local k3s node? (ADR-004)
- LLM policy: hosted API allowed, budget, or local only? (D11, before M4)
- Licensing policy: are source-available (BSL) licenses acceptable? Is there an approved-tools list?
- Edge node: container with limits, or real hardware?
- Scale targets: number of motors, sample rate, UI latency target.
- Vision dataset license (MVTec AD is non-commercial). (D10, before M7)

## Decisions pending

D4, D6–D12, D15, D16 are raised when their milestone comes up.
