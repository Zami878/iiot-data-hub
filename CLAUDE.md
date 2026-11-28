# IIoT Data Hub: Project Guide for Claude Code

> **⭐ SCOPE FIRST: read [ADR-008](docs/adr/008-prototype-scope.md) before anything else.**
> This is a **complete prototype** (pre-intern project), not a production system. ADR-008 overrides
> the production "definition of done" in section 3 and the milestones in section 6: every part of
> the problem statement must work end to end with tests, CI, basic security and docs; Kubernetes,
> CD, signing, TLS, tracing and load tests are stretch goals only. Current progress: `docs/STATUS.md`.

> Save this file at the repo root as `CLAUDE.md` (or keep it as `PROJECT_GUIDE.md` and import it from `CLAUDE.md`) so every Claude Code session loads it automatically.
> Optionally save the team's reference architecture image at `docs/architecture/reference-architecture.png`. It is a useful side reference for ideas and vocabulary, not a spec. The problem statement in section 1 defines scope, and we design our own architecture.

---

## 0. How we work together (read this first)

I am a pre-joining engineer at Incedo (Hi-Tech group). This is an internal-team project. It is not graded, but the company will judge my engineering quality by it. The goal is a **working, production-grade system**, not a demo.

**Your operating rules:**

1. **Stay close to the problem statement (section 1).** It defines scope. The reference diagram (section 2) is a good side reference: borrow from it where it helps, but we are not bound to it, and we may deviate when research shows a better design (record why in an ADR). Before adding anything, ask: which part of the problem statement does this serve? If nothing, flag it and ask before building.
2. **Do not silently make design decisions.** Whenever a design choice has real trade-offs (see the decision list in section 7), stop and do this:
   - Research it (web search; prefer official docs and primary sources; check current versions, because your training data may be stale).
   - Present 2-3 options in a short table: what it is, pros, cons, operational cost, fit for this project.
   - Label them clearly: the **best-quality option** (what a mature production team would pick with no constraints), the **balanced option** (best trade-off for this project given my time, skills and resources), and the **simplest option** (fastest to build, with its limits). Say which one you recommend and why.
   - Explain what would make us switch later (for example: scale, team size, compliance, cost), and what migrating away would cost.
   - Give a recommendation with reasons, then wait for my decision.
   - Record the outcome as an ADR in `docs/adr/` (template in the appendix), including why we chose it over the better and simpler alternatives, so I can explain the decision to my mentor and team.
3. **Working software over scaffolding.** Build in thin vertical slices. At every milestone I should be able to run one command and see real data flowing end to end.
4. **Never claim something works unless you ran it.** State what you ran and what the output was. If you could not run something, say so.
5. **Small steps.** Small commits, conventional commit messages, tests with every feature, CI green before moving on.
6. **Explain as you go.** I am rebuilding my hands-on coding skills. When you introduce a concept (MQTT QoS, Modbus registers, JWT, etc.), explain it in a few lines. Prefer code I can read and understand over clever code. Do not paste large amounts of code without telling me what it does.
7. **Ask when unsure.** A short question beats a wrong assumption. Batch your questions.

---

## 1. Problem statement (from the brief)

> - Develop industrial communication protocols on an edge platform
> - Simulate data flow for predictive maintenance use cases
> - Analytics spanning predictive, prescriptive, and agentic (autonomous) intelligence, and AI vision for automatic quality analysis

**What that means in plain terms:** simulated factory machines produce sensor data over industrial protocols. An edge layer ingests, normalizes and forwards it. ML detects faults and predicts remaining useful life. Prescriptions turn predictions into recommended actions. An AI agent, using tools, can answer questions and eventually create tickets and schedule maintenance. A vision model checks product quality.

---

## 2. Side reference: the team's "IIoT Data Hub" architecture (not binding)

The internal team shared this diagram as a good reference, not as the design to copy. Use it for vocabulary, ideas and a sanity check on our own architecture. Where our design differs, that is fine if it is justified. It was transcribed from a screenshot, so small labels may be off.

**Data flow (real time):**
```
Motor simulators (Motor 1..N; temperature, vibration, current, speed, load)
   | MQTT (sensor data)
   v
Device Layer (device ingestion & management: device onboarding, protocol handling, store to InfluxDB)
   | MQTT (sensor data)                      | raw readings
   v                                         v
Feature Service (pre-process & extract:    InfluxDB (time-series DB)
  pre-processing, feature extraction,         ^
  windowing)                                  | readings + features + ML predictions
   | REST (features)                          |
   v                                          |
API Gateway (route & orchestrate: API routing, security & auth, stream sensor data to UI,
             store to InfluxDB)
   | REST (features)                 | REST (results / UI data)
   v                                 v
ML Service (AI/ML inference:       Frontend (React UI: chat + dashboard, real-time monitoring,
  anomaly detection, fault           AI assistant, prescriptions, inventory status,
  classification, severity           maintenance tickets, schedules, reports & analytics)
  prediction, RUL prediction,
  health score)
```

**Agentic layer ("AI Orchestration Layer", marked planned):**
- MCP Server (tool calling and context management) and AI Agents (task automation and decision support).
- Enterprise tools exposed through MCP: inventory system, ticketing system, scheduler / CMMS.
- Flows: LLM request/response between the API gateway and the orchestration layer (`/agent/chat`), tool calls and results between ML service and orchestration layer.

**Phased roadmap shown on the diagram:**
1. **Phase 1, Chat Engine (MCP + LLM), "In Demo":** natural-language queries about the production line. Example queries: "What is the current status of Motor 3?", "Show me utilization trends for Line 1", "Why did an alert occur and what should I do?"
2. **Phase 2, Assisted Prescription Engine, "To start soon":** a maintenance assistant agent enriches ML prescriptions with inventory and support actions (required parts, availability, recommended actions, estimated downtime).
3. **Phase 3, Ticket and Workflow Automation, "To start soon":** a workflow agent creates maintenance tickets, assigns stakeholders, schedules maintenance, tracks progress, sends notifications (ticketing/CMMS, maintenance schedule).

**Stated business impact:** faster response time, optimized inventory use, reduced downtime, streamlined maintenance operations, higher asset reliability.

**In the brief but not on the diagram:** industrial protocols (Modbus, OPC UA) beyond MQTT, and AI vision for quality analysis. These are core to the problem statement, not optional extras. A natural fit is protocol adapters in the Device Layer and a vision service feeding the same store, but propose your own placement and confirm with me (decisions D9, D10).

---

## 3. Goal, non-goals, and definition of "production-ready"

**Goal:** a working end-to-end system that fulfils the problem statement, built to production standards in security, CI/CD, DevOps, observability and reliability. This is the differentiator: most people will stop at a demo.

**Non-goals (unless I say otherwise):** real hardware, multi-site fleet management, real ERP integrations (we mock inventory/CMMS behind the same interfaces the real ones would have), custom ML research.

**"Production-ready" means all of these are true (the Definition of Done for the whole project):**
- One command starts the full stack locally (`make up`), and a documented path deploys it to a Kubernetes-style environment.
- Every service has health/readiness endpoints, structured logs, metrics and traces.
- Authentication and authorization on every external interface; encrypted transport; no secrets in git.
- CI runs lint, type checks, unit and integration tests, security scans, and builds signed container images on every PR.
- CD deploys automatically to a staging environment, with a documented rollback.
- Failure is handled: broker down, DB down, model service slow, device disconnects. The system degrades gracefully and recovers on its own.
- Tests exist at every level (section 5.7), including evaluation of the LLM agent.
- Runbooks, ADRs, a threat model, and API docs exist and are current.

---

## 4. Components, responsibilities and contracts

Define each service by its job and its interfaces. Language and framework choices are decisions (section 7), but default to Python unless research says otherwise.

| Component | Responsibility | Inputs / outputs |
|---|---|---|
| **Motor simulators** | Produce realistic multivariate time series (temperature, vibration, current, speed, load) for N motors, with healthy operation, gradual degradation and injected faults. Controllable via API/CLI so we can trigger a fault on demand for demos and tests. Expose data via industrial protocols (Modbus TCP, OPC UA) and MQTT. | out: MQTT / Modbus / OPC UA |
| **Device Layer** | Southbound protocol adapters (MQTT first, then Modbus, OPC UA) behind one interface. Device onboarding and registry, register mapping and scaling, normalization to one internal schema, reconnect/retry, local buffering, write raw readings to InfluxDB, republish normalized data on MQTT. | in: protocols; out: MQTT, InfluxDB |
| **MQTT broker** | Message bus between layers. Topic taxonomy, auth, ACLs, TLS. | |
| **Feature Service** | Windowed feature extraction (rolling mean/std/min/max, rate of change, RMS, kurtosis, FFT bands for vibration), pre-processing (missing values, outliers, resampling). | in: MQTT; out: REST (features) |
| **API Gateway** | Single entry for the UI and agents: routing, authn/authz, rate limiting, request validation, streaming live sensor data to the UI (WebSocket or SSE), persisting readings + features + predictions to InfluxDB. | REST in/out |
| **ML Service** | Inference: anomaly detection, fault classification, severity prediction, RUL prediction, health score. Model registry integration, versioned models, drift/perf metrics. Plus an offline training pipeline. | in: REST (features); out: predictions |
| **InfluxDB** | Time-series store for readings, features and predictions. Retention and downsampling policies. | |
| **AI Orchestration Layer** | MCP server exposing tools (get machine status, query trends, get alert/prediction, check inventory, create ticket, schedule maintenance). Agents with strict tool permissions. Phase 1 chat first. | in: `/agent/chat`; out: tool calls |
| **Mock enterprise systems** | Inventory, ticketing/CMMS, scheduler behind clean interfaces, so real systems can replace them later. | |
| **Frontend (React)** | Chat + dashboard, live monitoring, prescriptions, inventory status, tickets, schedules, reports. | |
| **Vision module (extension)** | Defect detection/classification on product images (MVTec AD / NEU style datasets). Runs as a separate service. | |

### 4.1 Contracts you must define early (as versioned schemas in `/contracts`)

- **MQTT topic taxonomy**, for example `plant/{site}/line/{line}/motor/{motor}/{metric}` for raw data, and separate trees for features, predictions and alerts. Decide QoS and retained-message policy per topic.
- **Canonical reading schema:** `{schema_version, device_id, metric, value, unit, ts (UTC, RFC 3339), quality (good/stale/bad), source_protocol}`.
- **REST APIs** described in OpenAPI, with request/response validation.
- **Prediction schema:** `{motor_id, ts, model_version, anomaly_score, fault_class, severity, rul_hours, health_score, explanation}`.
- **MCP tool schemas** with typed inputs/outputs and explicit permission levels (read-only vs. write).

Contract tests must verify every producer/consumer pair against these schemas.

---

## 5. Production-readiness pillars

For each pillar below, propose concrete tooling via the decision process (section 0, rule 2). The lists are the expected scope, not final choices.

### 5.1 Security (this is a top priority)
- **Threat model** (STRIDE) for each trust boundary: device to edge, edge to core, UI to gateway, LLM/agent to tools. Keep it in `docs/security/threat-model.md` and update it as the system changes.
- **Identity and access:** authn on the gateway (OIDC/JWT; choose provider), role-based authorization (operator, maintenance engineer, admin), service-to-service auth.
- **Transport:** TLS everywhere; mTLS for device-to-broker and service-to-service where practical. MQTT per-client credentials or certificates and topic ACLs (least privilege per device).
- **Secrets:** none in git or images. Use a secrets manager or sealed/encrypted secrets; document rotation.
- **Container hardening:** minimal base images, non-root, read-only filesystem, dropped capabilities, resource limits, pinned digests.
- **Supply chain:** dependency pinning, vulnerability scanning, SBOM generation, image signing and verification, secret scanning in CI and pre-commit.
- **Input validation** at every boundary (schemas, size limits, rate limits).
- **LLM and agent security:**
  - Treat all tool output and user text as untrusted (prompt injection).
  - Least-privilege tool access; write actions (create ticket, schedule) require explicit policy or human approval, and are logged.
  - Deterministic guardrails for risky decisions. The LLM explains and proposes, rules and policy decide.
  - Full audit trail of prompts, tool calls and actions (with PII/secret redaction).
  - Cost and rate limits on LLM calls.
- **Audit logging** for security-relevant and agent actions, immutable where possible.

### 5.2 CI/CD
- **CI on every PR:** lint and format, type check, unit tests, integration tests (ephemeral dependencies such as broker and InfluxDB), contract tests, container build, vulnerability scan, secret scan, SAST, SBOM, license check. Coverage thresholds.
- **Pre-commit hooks** mirroring the fast CI checks.
- **CD:** build once, promote the same image through environments. Staging deploys automatically from `main`; production-style deploys are gated. Semantic versioning, changelog generated from conventional commits, signed images, documented rollback.
- **Environments:** local (compose), staging, production-like. Config via environment, never baked into images.
- **Branching:** trunk-based with short-lived branches; protected `main`; required reviews and checks.

### 5.3 DevOps / infrastructure
- **Local:** Docker Compose profiles (`core`, `agent`, `vision`, `observability`).
- **Deployable:** Kubernetes manifests via Helm or Kustomize, tested on a local cluster (k3d/kind/k3s). Decide whether GitOps is worth it.
- **Infrastructure as code** for anything beyond the cluster (decide if Terraform is warranted).
- **Edge story:** document and demonstrate how the Device Layer runs on a constrained edge node (resource limits, offline buffering, reconnect).
- **Backup and restore** for InfluxDB and model registry, with a tested restore procedure.

### 5.4 Observability
- **Logs:** structured JSON with correlation IDs across services.
- **Metrics:** RED metrics per service (rate, errors, duration), plus domain metrics (messages/sec, ingestion lag, prediction latency, model drift, agent tool-call success).
- **Traces:** OpenTelemetry across MQTT, REST and agent calls where possible.
- **Dashboards and alerts:** service health, pipeline lag, data freshness per device, model performance. Alerts with runbook links.
- **SLOs:** define a few (for example, 99% of readings visible in the UI within N seconds; anomaly alert latency). Measure them.

### 5.5 Reliability
- Idempotent consumers and at-least-once handling with deduplication.
- Backpressure and bounded queues. Retry with backoff and jitter. Dead-letter handling for bad messages.
- Graceful shutdown and startup ordering; readiness depends on real dependencies.
- Device-offline detection (stale data flags), reconnect logic, buffering when the broker is down.
- Failure-injection tests (kill the broker, drop the DB, slow the ML service) with documented expected behavior.

### 5.6 Data and ML operations
- **Data:** InfluxDB retention and downsampling, schema/versioning of stored fields, data-quality checks.
- **Simulation realism:** calibrate degradation behavior against public run-to-failure datasets (NASA C-MAPSS for RUL; IMS/PRONOSTIA bearing data for vibration behavior; AI4I 2020 for a tabular baseline). Verify current availability and licenses through research.
- **ML lifecycle:** reproducible training pipeline, experiment tracking and model registry (for example MLflow), versioned models, model cards, offline evaluation with proper time-based splits (no leakage), shadow/canary rollout of new models, drift and performance monitoring.
- **Start simple:** Isolation Forest / autoencoder for anomalies, gradient boosting (XGBoost/LightGBM) for fault classification and severity, a baseline then sequence model for RUL, rule-based prescriptions. Add complexity only where metrics justify it. Explainability (for example SHAP) so a maintenance engineer can see why a motor was flagged.
- **Agent resource budget:** the agent must be low-resource. Event-driven (wakes on alerts or user queries), deterministic decisions in code, a small or hosted LLM used only for language and tool selection, short bounded tool loops.

### 5.7 Testing strategy
- **Unit** tests for logic (feature extraction, adapters, scaling, rules).
- **Contract** tests for MQTT payloads and REST APIs.
- **Integration** tests with real broker and DB in containers.
- **End-to-end** test: start simulator, inject a fault, assert an alert and prediction reach the API/UI within an SLO.
- **Load/soak** test: N motors at configured rates; find the limits and document them.
- **Security** tests: authz bypass attempts, malformed payloads, ACL checks, prompt-injection test cases against the agent.
- **ML tests:** data/schema checks, regression thresholds on a fixed evaluation set.
- **LLM evals:** a fixed set of example questions (like the three on the diagram) with expected tool calls and answer criteria, run in CI where feasible.

### 5.8 Documentation
`README` (quickstart in minutes), architecture docs with diagrams (kept in sync with the code), ADRs, runbooks (what to do when each alert fires), threat model, API docs, contributing guide, and a "demo script" that shows the end-to-end story.

---

## 6. Delivery milestones (vertical slices, not dates)

Each milestone ends with something runnable, CI-green, and demonstrable.

- **M0, Walking skeleton:** repo, monorepo layout, CI from day one, Compose stack: simulator publishes to MQTT, Device Layer writes to InfluxDB, API serves the latest readings, a minimal UI shows live values. Docs and ADRs started.
- **M1, Real pipeline:** contracts and schemas, topic taxonomy, feature service, auth on the gateway, broker TLS and ACLs, observability baseline, integration and contract tests.
- **M2, Industrial protocols:** Modbus and OPC UA adapters in the Device Layer behind a common interface; simulators expose those protocols; register mapping via config; reconnect and buffering tests.
- **M3, Predictive analytics:** training pipeline, model registry, ML service (anomaly, fault class, severity, RUL, health score), predictions persisted and shown in the UI, drift/perf metrics.
- **M4, Phase 1 agent (chat):** MCP server with read-only tools, `/agent/chat` through the gateway, security guardrails and audit log, LLM eval suite.
- **M5, Phase 2 (prescriptions):** prescription engine (rules first), mock inventory system via MCP, enriched prescriptions with parts, availability, downtime estimate.
- **M6, Phase 3 (workflow automation):** ticketing/CMMS mock, scheduling, notifications; write actions with approval policy and audit.
- **M7, Vision module:** defect detection service integrated through the same gateway/InfluxDB path, shown in the UI.
- **M8, Hardening:** Kubernetes deployment, CD to staging, load and failure-injection tests, backup/restore drill, threat model review, runbooks, final demo script.

Re-order if I say so, but never skip tests, CI or security for a milestone.

---

## 7. Decisions to make together (research first, then ask me)

Do not decide these alone. For each: research, compare options in a table, recommend, wait for my answer, write an ADR. Raise them when they become relevant, not all at once.

| ID | Decision | Options to research (examples) | Key criteria |
|---|---|---|---|
| D1 | Repo and language strategy | Python monorepo vs polyglot; uv/poetry; Go for hot paths | My learning goals, team fit, speed |
| D2 | MQTT broker | Mosquitto, EMQX, HiveMQ CE, NATS | Security features (ACL/TLS), clustering, footprint |
| D3 | Edge runtime | Own lightweight runtime, EdgeX Foundry, Eclipse Kura, Azure IoT Edge, AWS Greengrass | Fit to "edge platform" in brief, complexity |
| D4 | Protocol libraries | pymodbus, asyncua, alternatives | Maintenance status, async support |
| D5 | Time-series DB version | InfluxDB 2.x vs 3.x (verify current state and licensing) | Query language, licensing, ops cost |
| D6 | API gateway | FastAPI-based custom gateway, Kong, Traefik, Envoy | Auth, streaming, simplicity |
| D7 | Auth | Keycloak, Authentik, cloud IdP, simple JWT | Production realism vs effort |
| D8 | ML stack | scikit-learn/XGBoost/LightGBM, PyTorch for sequences, MLflow | Accuracy, explainability, footprint |
| D9 | Protocol placement | Where Modbus/OPC UA enters the pipeline (for example, adapters in a device layer ahead of MQTT) | Fit to problem statement, simplicity |
| D10 | Vision integration | Separate service, YOLO vs anomaly-based models, dataset choice | Edge cost, data availability |
| D11 | LLM and MCP | Local small model (Ollama/llama.cpp) vs hosted API; MCP SDK; agent framework or none | Resource budget, privacy, tool-call reliability |
| D12 | Frontend | React + Vite, charting library, real-time transport (WebSocket vs SSE) | Real-time performance, simplicity |
| D13 | Deployment target | Compose only vs k3s/k3d, Helm vs Kustomize, GitOps | Realism vs effort |
| D14 | CI/CD platform | GitHub Actions vs alternatives; registry; signing | Where the repo will live |
| D15 | Observability stack | OpenTelemetry + Prometheus + Grafana + Loki/Tempo | Footprint, integration |
| D16 | Secrets management | SOPS, sealed secrets, Vault, cloud secret store | Complexity vs safety |

Also ask me: **which part(s) of the system I am personally expected to own** (my mentor may assign me a slice, such as the Device Layer with industrial protocols). Design all boundaries cleanly so any slice can be owned independently.

---

## 8. Repository layout (starting proposal; adjust through an ADR)

```
.
├── CLAUDE.md / PROJECT_GUIDE.md
├── docs/
│   ├── architecture/        # reference diagram + C4-style diagrams
│   ├── adr/                 # architecture decision records
│   ├── security/            # threat model, controls
│   └── runbooks/
├── contracts/               # JSON Schema / OpenAPI / MCP tool schemas
├── services/
│   ├── simulator/
│   ├── device-layer/
│   ├── feature-service/
│   ├── api-gateway/
│   ├── ml-service/
│   ├── mcp-server/
│   ├── agents/
│   ├── mock-inventory/ mock-ticketing/
│   ├── vision-service/
│   └── frontend/
├── ml/                      # training pipelines, notebooks, evaluation
├── deploy/                  # compose, helm/kustomize, IaC
├── tests/                   # e2e, load, security, llm-evals
├── .github/workflows/
├── Makefile                 # make up | down | test | lint | e2e | scan
└── README.md
```

---

## 9. Working agreements

- Branch per change, PR with description, tests and docs updated in the same PR.
- Conventional commits. No force-push to `main`.
- Every new external dependency needs a one-line justification and a license check.
- No fake or hardcoded data in non-test code paths; simulators are the only data source for now, and they are clearly labeled as simulated.
- Prefer boring, well-maintained tools unless there is a clear reason.
- If a requirement is ambiguous, ask. If scope grows beyond the problem statement, ask.
- At the end of each work session, update a short `docs/STATUS.md`: what works, what is next, open questions, decisions pending.

---

## 10. Kickoff prompt (paste this into the first Claude Code session)

> Read `CLAUDE.md` (this guide). The image at `docs/architecture/reference-architecture.png`, if present, is only a side reference. Do not write application code yet.
>
> 1. Summarize your understanding of the problem statement in your own words and sketch the architecture you would propose, noting where you would borrow from or differ from the reference diagram, and why.
> 2. List the questions you need answered before starting, batched and prioritized.
> 3. Do the research for decisions D1, D2, D3 and D13 (current versions, maintenance status, licensing), and present options tables with recommendations.
> 4. Propose the exact scope of M0 (walking skeleton) with acceptance criteria and a task list.
> 5. Wait for my decisions before creating the repo structure.

---

## Appendix A: ADR template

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

## Appendix B: Simulator realism checklist
- Per-motor baselines with noise; load-dependent temperature and current.
- Degradation modes: bearing wear (vibration rises slowly, then sharply near failure), overheating, imbalance, electrical fault.
- Fault injection API: `POST /faults {motor, type, severity, ramp_time}`.
- Reproducible runs via seeds; recorded run-to-failure traces for tests.
- Missing data, sensor drift, stuck values, and out-of-range spikes to test the pipeline's robustness.

## Appendix C: Pull request checklist
- [ ] Which part of the problem statement does this serve?
- [ ] Tests added and passing; CI green
- [ ] Contracts updated and versioned if interfaces changed
- [ ] Security implications reviewed (authz, input validation, secrets, logging)
- [ ] Observability added (logs, metrics, traces)
- [ ] Docs, ADR and runbook updated
- [ ] Failure modes considered
