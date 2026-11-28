# ADR-008: Build a complete prototype, not a production system

Status: accepted
Date: 2026-11-29
Decision owner: project owner ("a full prototype, pre-intern type of project")

## Context

The project guide (`CLAUDE.md`, section 3) sets a production-grade definition of done:
Kubernetes, CD to staging, signed images, mTLS everywhere, SLOs, load tests, backup drills.
The project owner has clarified that this is a **pre-intern prototype** built solo, with details
of the eventual assignment unknown. The goal is still to cover the whole problem statement end to end,
with clean engineering, at a depth one person can finish.

## Options considered

| Label | Option | Pros | Cons |
|---|---|---|---|
| Best-quality | Keep the full production definition of done | Most impressive if finished | Very likely not finished; time goes to infrastructure, not to the problem statement |
| **Balanced (chosen)** | **Every part of the problem statement works end to end**, with a solid engineering baseline (tests, CI, security basics, docs); production extras become optional stretch goals | Finishable; demonstrates both breadth and good habits | Not deployable to a real plant as-is (and isn't meant to be) |
| Simplest | A demo: notebooks and scripts, no CI or tests | Fastest | Doesn't show engineering quality, which is what the company will judge |

## Decision

**Must have (the prototype's definition of done):**
- Simulated motors with degradation and on-demand fault injection, exposed over **MQTT, Modbus TCP and OPC UA**.
- A Device Layer (the edge) that reads all three protocols, normalises readings, and buffers briefly when the broker is down.
- Feature extraction, then ML: anomaly detection, fault classification, remaining useful life (RUL) and health score.
- Rule-based prescriptions (recommended actions).
- An AI agent through MCP: chat with read-only tools; one write tool (create maintenance ticket) that needs user approval; mock inventory and ticketing.
- A vision service that flags defective product images.
- A React dashboard plus chat.
- `make up` starts everything with Docker Compose. A demo script tells the end-to-end story.
- Engineering baseline:
  - unit tests for logic, a few integration tests and one end-to-end test;
  - CI running lint, type checks, tests and security scans (Trivy, gitleaks);
  - health endpoints and structured logs;
  - broker username/password and ACLs; simple JWT login on the API; no secrets in git;
  - README, ADRs and a one-page threat model.

**Stretch (only if time allows, in this order):** Prometheus and Grafana dashboards → broker
TLS → Kubernetes manifests on kind → OpenTelemetry tracing → signed images and SBOM → load test.

**Out of scope:** CD to staging, GitOps, mTLS everywhere, formal SLOs, backup/restore drills,
model drift monitoring, Keycloak or other external identity providers.

## Effect on earlier ADRs

- ADR-004 (deployment): Compose is the deployment target; Kubernetes becomes a stretch goal.
- ADR-006 (CI/CD): CI stays; image signing, SBOM and CD become stretch goals.
- ADR-001, 002, 003, 005, 007: unchanged; they already chose the lighter options.

## Revised milestones

| | Milestone | Shows |
|---|---|---|
| M0 | Walking skeleton: simulator → MQTT → Device Layer → InfluxDB → API → web page, with CI | Data flows end to end |
| M1 | Industrial protocols: Modbus TCP and OPC UA in simulator and Device Layer; fault injection | "Protocols on an edge platform" |
| M2 | Features + ML: anomaly, fault class, RUL, health score; React dashboard | Predictive maintenance |
| M3 | Agent chat (MCP, read-only tools) | Agentic intelligence, phase 1 |
| M4 | Prescriptions, mock inventory and ticketing, ticket creation with approval | Prescriptive + phases 2–3 |
| M5 | Vision quality check | AI vision |
| M6 | Polish: JWT auth, threat model, demo script, stretch goals | Engineering quality |

## When to revisit

- The internship assigns a slice for production: raise that slice to the guide's full definition of done.
  The ADRs already describe the production path for each piece.

## Consequences

- Good: a finishable plan that still covers every line of the brief.
- Bad: "production-ready" claims must be avoided; the README calls it a prototype.
