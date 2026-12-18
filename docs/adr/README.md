# Architecture Decision Records

> **⭐ Start with [ADR-008: Build a complete prototype](008-prototype-scope.md).** It sets the scope
> every other decision works within.

An ADR records one significant design decision: the context, the options we weighed,
what we chose, and when we would revisit it. ADRs are never edited after acceptance
except to change their status; a changed decision gets a new ADR that supersedes the old one.

| ADR | Title | Status | Guide ref |
|---|---|---|---|
| [001](001-repo-and-language.md) | Python monorepo on a uv workspace | accepted | D1 |
| [002](002-mqtt-broker.md) | Eclipse Mosquitto as the MQTT broker | accepted | D2 |
| [003](003-edge-runtime.md) | Own lightweight edge runtime (Device Layer) | accepted | D3 |
| [004](004-deployment-target.md) | Compose locally, Kustomize on kind/k3s later | accepted, Kubernetes now stretch (008) | D13 |
| [005](005-time-series-database.md) | InfluxDB 3 Core, verified by a spike in M0 | accepted (spike passed) | D5 |
| [006](006-ci-cd-platform.md) | GitHub Actions, GHCR and cosign | accepted, signing now stretch (008) | D14 |
| [007](007-event-driven-data-path.md) | Event-driven data path with an explicit edge/core boundary | accepted | architecture |
| [008](008-prototype-scope.md) | Build a complete prototype, not a production system | accepted | scope |
| [009](009-protocol-libraries.md) | pymodbus and asyncua for Modbus TCP and OPC UA | accepted | D4, D9 |
| [010](010-ml-stack.md) | scikit-learn + LightGBM + SHAP, versioned model files | accepted | D8 |
| [011](011-analytics-pipeline.md) | Analytics pipeline over MQTT: readings → features → predictions | accepted | refines 007 |
| [012](012-frontend.md) | React + TypeScript + Vite, design tokens, hand-built SVG charts | accepted | D12 |
| [013](013-llm-and-agent.md) | Claude via the Messages API, our own MCP server and agent loop | accepted | D11 |
| [014](014-prescriptions-and-approval.md) | Rule-based prescriptions, a mock CMMS, human approval for every write | accepted | Phase 2–3 |
| [015](015-vision.md) | Vision quality check on synthetic images, features + LightGBM | accepted | D10 |
| [016](016-login-and-roles.md) | Login and roles in the API gateway (signed session cookie) | accepted | D7 |
| [017](017-cmapss-benchmark.md) | Benchmark the RUL method on NASA C-MAPSS | accepted | ML validation |
| [018](018-real-image-vision.md) | Real-photo defect detection with PatchCore (VisA, MVTec AD) | accepted | D10 |
| [019](019-gemini-as-optional-model.md) | Gemini as an optional second model for the assistant | accepted | D11 |

"Provisional" means the decision stands, but a named open question could overturn it
cheaply; the ADR says what that question is.

## Template

```
# ADR-NNN: <title>
Status: proposed | accepted | superseded by ADR-XXX
Date:
## Context
## Options considered (with pros/cons), labeled best-quality / balanced / simplest
## Decision
## Why we chose this (and why not the better or simpler alternatives)
## When to revisit (triggers to switch, and the cost of switching)
## Consequences (good, bad, follow-ups)
## References (links to the sources you researched)
```
