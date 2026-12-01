# IIoT Data Hub (prototype)

A complete **prototype** of an industrial IoT platform: simulated factory motors speak industrial
protocols, an edge layer collects and normalises their data, and analytics (predictive, prescriptive,
agentic AI, vision) build on top. All data is **simulated**. Scope and limits are in
[ADR-008](docs/adr/008-prototype-scope.md); progress is in [docs/STATUS.md](docs/STATUS.md).

**Status: all milestones M0–M6 done** (see [docs/STATUS.md](docs/STATUS.md)). Demo: [docs/demo.md](docs/demo.md). Three simulated motors speak MQTT, Modbus TCP
and OPC UA; the edge Device Layer collects them; a feature service and an ML service turn the
data into fault diagnoses, severity, time to failure and health scores with explanations; a
React dashboard shows it live in light and dark mode, and a maintenance assistant (Claude Opus 5.5
through our own MCP server) answers questions about the plant from live data. A rule-based prescription engine and a mock CMMS
turn diagnoses into actions, parts and work orders; the assistant can draft tickets, but nothing is
written until a person approves it (ADR-014). A simulated inspection camera photographs every part and
a vision model flags scratches, spots and cracks with their location (ADR-015).

```
simulator ─ motor-1 ─MQTT──────► mosquitto ─┐
          ─ motor-2 ─Modbus TCP ────────────┼─► device-layer ─► readings ─► feature-service ─► ml-service
          ─ motor-3 ─OPC UA ────────────────┘       │              (MQTT)        │  (MQTT)        │
  ▲                                                 ▼                            ▼                ▼
  └── fault-injection API (make fault)          InfluxDB ◄──────────────────────┴────────────────┘
                                                    ▲
                                    api-gateway ────┘ ◄── dashboard (React, nginx) ◄── browser
```

![Dashboard, light mode](docs/design/screenshots/dashboard-light-desktop.png)

## Quickstart

Requirements: Docker with Compose v2, GNU Make, Python 3, and [uv](https://docs.astral.sh/uv/).

```sh
make up        # generates local secrets, builds images, starts everything, waits until healthy
```

Then open the dashboard at <http://127.0.0.1:8080> and sign in. Three demo users (`operator`,
`maintenance`, `admin`) are created by `make up`; their passwords are in your `.env`. API docs:
<http://127.0.0.1:8000/docs>.

Watch a motor degrade and the model diagnose it (vibration climbs over two minutes):

```sh
make fault MOTOR=motor-2 FAULT=bearing_wear RAMP=120   # also: overheating, imbalance, electrical
make repair MOTOR=motor-2
```

```sh
make test-integration   # end-to-end checks against the running stack
make logs               # follow all service logs (JSON)
make down               # stop (keeps data);  make clean  also deletes data
```

## The assistant (optional)

The assistant needs your own Anthropic API key. Add it to `.env` yourself (never commit it or paste
it anywhere else), then run `make up` again:

```sh
ANTHROPIC_API_KEY=sk-ant-...
```

Without a key everything else works and the Assistant view explains what is missing. Every chat is
bounded (read-only tools, at most 6 tool rounds, rate limited) and written to an audit log (ADR-013).
`make eval-llm` runs a fixed set of evaluation questions against the live assistant; it calls the
model, so it costs a little money.

## Development

```sh
make sync      # install all Python dependencies from uv.lock
make check     # Python: lint + type check + unit and contract tests
make ui-check  # dashboard: lint + type check + tests + build
make ui-dev    # dashboard with hot reload on http://127.0.0.1:5173 (needs make up)
make train     # retrain the motor models from simulated run-to-failure episodes
make benchmark-cmapss  # score the RUL method on NASA's C-MAPSS turbofan data (ADR-017)
make benchmark-vision  # PatchCore on real VisA circuit-board photos, CPU only (ADR-018)
uv run vision-train  # retrain the vision model from synthetic images
uv run pre-commit install   # run the fast checks before every commit
make help      # list all targets
```

| Path | What lives there |
|---|---|
| `libs/common` | Canonical reading schema, InfluxDB access, JSON logging |
| `services/simulator` | Motor physics + faults; serves MQTT, Modbus TCP and OPC UA; fault API |
| `services/device-layer` | Edge layer: MQTT/Modbus/OPC UA adapters, device registry, buffered writes |
| `services/feature-service` | 60 s window features from readings (MQTT in, MQTT out) |
| `services/ml-service` | Anomaly, fault class, severity, RUL, health score, SHAP factors |
| `services/api-gateway` | REST API for the dashboard (and the agent, M3) |
| `services/mcp-server` | MCP server: read-only plant tools for AI agents (ADR-013) |
| `services/agent` | The assistant: Claude + MCP tools, bounded, permissioned, audited, writes need approval |
| `services/vision-service` | Simulated inspection camera, synthetic images, defect classifier (ADR-015) |
| `services/cmms` | Mock CMMS: spare parts, tickets, schedules, prescription rules (ADR-014) |
| `frontend/` | React dashboard and assistant (ADR-012) |
| `ml/` | Training pipeline, versioned models with model cards, [NASA C-MAPSS](ml/benchmarks/cmapss/README.md) and real-photo vision ([VisA](ml/benchmarks/vision-visa/README.md), [MVTec](ml/benchmarks/vision-mvtec/README.md)) benchmarks |
| `contracts/` | JSON Schemas generated from the code (`make contracts`) |
| `deploy/` | Dockerfile, Compose stack, Mosquitto config, device registry, CMMS rules and parts |
| `tests/contract` | Simulator ↔ Device Layer agreement for every protocol |
| `tests/integration` | End-to-end checks against the running stack |
| `tests/llm_evals` | Assistant evaluation questions (opt-in, costs money) |
| `docs/adr/` | Architecture decisions: start with ADR-008 |

## Security notes

- Every clone generates its own random MQTT passwords and InfluxDB token (`make env`) into
  `.env` and `secrets/`, both gitignored. Nothing secret is committed.
- The broker rejects anonymous clients; each service has its own login and topic permissions.
- Published on 127.0.0.1 only: dashboard (8080), API (8000), service stats (8001–8004; the
  simulator's fault API needs a token) and the broker (1883). Modbus and OPC UA stay on the internal network.
- Containers run as non-root, with read-only filesystems and no Linux capabilities.
- Sign-in with roles on every API (ADR-016); assistant writes need a person's approval (ADR-014).
- Threat model: [docs/security/threat-model.md](docs/security/threat-model.md); runbooks:
  [docs/runbooks/README.md](docs/runbooks/README.md).
- Not yet (stretch goals): TLS, OPC UA certificate security, Kubernetes, tracing.
