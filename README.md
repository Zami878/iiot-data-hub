# IIoT Data Hub

**An edge-to-AI industrial IoT platform, built as a complete working prototype.** Simulated
factory motors speak real industrial protocols. An edge layer collects and normalises their data,
machine learning predicts faults and time to failure, a rule engine prescribes what to do, an AI
assistant answers questions and drafts work orders that a person approves, and a vision model
checks product quality.

[![ci](https://github.com/Zami878/iiot-data-hub/actions/workflows/ci.yml/badge.svg)](https://github.com/Zami878/iiot-data-hub/actions/workflows/ci.yml)

**See it running:** live demo at <https://172-198-164-178.sslip.io> (sign-in details are shared
with reviewers directly) · [demo video](https://github.com/Zami878/iiot-data-hub/releases/tag/v1.0.0)
(`iiot-data-hub-demo.mp4` on the v1.0.0 release).

All plant data is **simulated** (no real machines are involved). The models were also checked on
real public datasets: NASA C-MAPSS, VisA and MVTec AD (see [Results](#results)).

![Dashboard overview](docs/design/screenshots/dashboard-light-desktop.png)

---

## Contents
- [What it does](#what-it-does)
- [Architecture](#architecture)
- [Run it on your machine](#run-it-on-your-machine)
- [A 5-minute tour](#a-5-minute-tour)
- [Results](#results)
- [How it is engineered](#how-it-is-engineered)
- [Repository map](#repository-map)
- [Documentation](#documentation)

## What it does

The brief had three parts. Here is where each one lives:

| The brief asked for | What was built |
|---|---|
| **Industrial communication protocols on an edge platform** | Three simulated motors publish over **MQTT**, **Modbus TCP** and **OPC UA**. The edge **Device Layer** has one adapter per protocol behind a common interface, a device registry with register mapping and scaling, reconnect with backoff, buffered writes, and stale-data detection. |
| **Simulated data flow for predictive maintenance** | Motor physics with load-dependent temperature and current, noise, and four fault types (bearing wear, overheating, imbalance, electrical) that you can inject on demand. Data flows: readings → 60 s feature windows (RMS, kurtosis, slopes, …) → ML. |
| **Predictive analytics** | LightGBM models for fault class, severity, remaining useful life and a health score, plus an Isolation Forest for anomalies, with SHAP explanations ("why the model thinks so"). |
| **Prescriptive analytics** | A rule-based prescription engine turns a diagnosis into urgency, step-by-step actions, required parts with live stock from a mock CMMS, and estimated downtime. |
| **Agentic (autonomous) intelligence** | A maintenance assistant (Claude or Gemini, through our own **MCP server**) answers questions from live data and can draft tickets. It only **proposes** changes: a person approves each one, and every step is audited. |
| **AI vision for quality analysis** | A simulated inspection camera photographs every part, and a vision model flags scratches, spots and cracks and shows where they are. A PatchCore benchmark on **real** circuit-board photos is included. |

## Architecture

```mermaid
flowchart LR
  subgraph Plant["Plant (simulated)"]
    M1["Motor 1"] -- MQTT --> B
    M2["Motor 2"] -- "Modbus TCP" --> DL
    M3["Motor 3"] -- "OPC UA" --> DL
  end
  B["Mosquitto broker<br/>per-service logins + ACLs"] --> DL
  DL["Edge Device Layer<br/>adapters · registry · buffering"] -- readings --> DB[("InfluxDB 3")]
  DL -- "readings (MQTT)" --> FS["Feature Service<br/>60 s windows"]
  FS -- "features (MQTT)" --> ML["ML Service<br/>fault · severity · RUL · health · SHAP"]
  FS --> DB
  ML --> DB
  DB --> GW["API Gateway<br/>sign-in · roles · REST"]
  GW --> UI["React dashboard"]
  UI -- chat --> AG["Agent<br/>(Claude or Gemini)"]
  AG -- "MCP tools" --> MCP["MCP Server"]
  MCP --> GW
  MCP --> CMMS["Mock CMMS<br/>parts · tickets · rules"]
  GW --> CMMS
  CAM["Vision Service<br/>camera + defect model"] --> GW
```

Each box is its own container (12 in total), and `make up` starts them all. Why each piece was
chosen is written down in the [architecture decision records](docs/adr/README.md); the full
[architecture reference](docs/architecture.md) covers ports, topics, APIs and failure behaviour.

## Run it on your machine

You need about **4 GB of free RAM** and **5 GB of disk**. The first build takes 5–10 minutes;
later starts take seconds.

### 1. Install the prerequisites (once)

| | Linux | macOS | Windows |
|---|---|---|---|
| Docker + Compose v2 | [Docker Engine](https://docs.docker.com/engine/install/) | [Docker Desktop](https://docs.docker.com/desktop/setup/install/mac-install/) | [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) with the **WSL 2** backend |
| Git and Make | `sudo apt install git make` (or your distro's equivalent) | `xcode-select --install` | Inside WSL (Ubuntu): `sudo apt install git make` |
| uv | `curl -LsSf https://astral.sh/uv/install.sh \| sh` | same | same, inside WSL |

On Windows, run every command below **inside the WSL Ubuntu terminal**, not in PowerShell.

### 2. Start it

```sh
git clone https://github.com/Zami878/iiot-data-hub.git
cd iiot-data-hub
make up
```

`make up` generates fresh random passwords for this copy (into `.env` and `secrets/`, both
gitignored), builds the images, starts everything, and waits until every service is healthy.
It ends with:

```
Stack is up:  dashboard http://127.0.0.1:8080   API docs http://127.0.0.1:8000/docs
```

### 3. Sign in

Open <http://127.0.0.1:8080>. There are three demo users with different rights:

| User | Can |
|---|---|
| `operator` | view everything and ask the assistant |
| `maintenance` | also approve or reject the assistant's proposals, and upload images |
| `admin` | everything |

Their passwords were generated for your copy. Show the one you need with:

```sh
grep MAINTENANCE_PASSWORD .env
```

### 4. (Optional) Turn on the AI assistant

Everything else works without this step. The assistant needs **one** API key, from either
provider ([ADR-019](docs/adr/019-gemini-as-optional-model.md)):

| Provider | Cost | Get a key |
|---|---|---|
| Claude (Anthropic), the default | prepaid credit; a few cents per question at most | [console.anthropic.com](https://console.anthropic.com/) → API Keys |
| Gemini (Google) | free tier with daily limits | [aistudio.google.com](https://aistudio.google.com/apikey) → Create API key |

Add it to `.env` and restart:

```sh
echo 'ANTHROPIC_API_KEY=sk-ant-your-key' >> .env   # or: echo 'GEMINI_API_KEY=your-key' >> .env
make up
```

If both are set, Claude is used. The key stays in your `.env` and is never committed. Chats are
limited to 10 per minute and 200 per day (set `AGENT_MAX_CHATS_PER_DAY` in `.env` to change the
daily cap). Without a key, the Assistant view says it isn't configured and explains how to add one.

### 5. Stop it

```sh
make down     # stop, keep the data
make clean    # stop and delete all data
```

Something not working? See the [runbooks](docs/runbooks/README.md): each entry describes a
symptom, why it happens, and how to fix it.

## A 5-minute tour

1. **Overview.** Three motors, each over a different protocol, with live values, health scores and
   vibration plotted against the ISO 10816 severity zones.
2. **Break a motor.** In a terminal:
   ```sh
   make fault MOTOR=motor-2 FAULT=bearing_wear RAMP=180   # also: overheating, imbalance, electrical
   ```
   Within about a minute the model reports **bearing wear**. Health falls, a time to failure
   appears, and "Why the model thinks so" lists the vibration features behind the call.
3. **Maintenance.** The prescription shows urgency, steps, downtime and the parts needed, with
   stock levels.
4. **Assistant.** Ask *"Which motor needs attention, and why?"*, then *"Create a ticket for it."*
   The assistant proposes the ticket, and nothing is written until you click **Approve**.
5. **Quality.** Click a failed part to see where the defect is, or upload your own PNG.
6. **Repair:** `make repair MOTOR=motor-2`, and the motor goes back to healthy.

The full presenter script is in [docs/demo.md](docs/demo.md). To host it with HTTPS on a small VM, see [docs/deploy-cloud.md](docs/deploy-cloud.md).

| Assistant (live answer, tools it used) | Maintenance (prescription, parts, tickets) | Quality (defect located) |
|---|---|---|
| ![Assistant](docs/design/screenshots/assistant-dark-desktop.png) | ![Maintenance](docs/design/screenshots/maintenance-light-desktop.png) | ![Quality](docs/design/screenshots/quality-light-desktop.png) |

| Alerts (fault episodes from the prediction history) | Edge (protocols, ingest rate, buffer, clock fixes) |
|---|---|
| ![Alerts](docs/design/screenshots/alerts-light-desktop.png) | ![Edge](docs/design/screenshots/edge-dark-desktop.png) |

## Results

**Motor models, on held-out simulated run-to-failure episodes** ([model card](ml/models/v1/model_card.json)):

| Task | Metric | Result |
|---|---|---|
| Fault classification (5 classes) | macro-F1 | 0.937 |
| Severity | mean absolute error (0–1 scale) | 0.036 |
| Remaining useful life | median absolute error | 0.30 h |
| Anomaly detection | ROC AUC | 0.89 |

**The same RUL method on real data: NASA C-MAPSS turbofan engines** ([ADR-017](docs/adr/017-cmapss-benchmark.md),
[details](ml/benchmarks/cmapss/README.md)). RMSE in cycles, lower is better:

| | FD001 | FD002 | FD003 | FD004 |
|---|---|---|---|---|
| **This project** | **11.34** | **12.89** | **11.97** | **14.08** |
| Linear baseline | 16.86 | 16.59 | 17.48 | 20.26 |
| CNN, Li et al. 2018 | 12.6 | 22.4 | 12.6 | 23.3 |
| LSTM + attention, Da Costa et al. 2019 | 14.0 | 17.7 | 12.7 | 20.2 |

**Vision on real photos: PatchCore** ([ADR-018](docs/adr/018-real-image-vision.md)). It runs on a
laptop CPU in about 120–160 ms per image:
- VisA circuit boards: mean image AUROC **0.969** ([details](ml/benchmarks/vision-visa/README.md))
- MVTec AD: screw 0.913, metal nut 0.997, cable 0.992, transistor 0.999 ([details](ml/benchmarks/vision-mvtec/README.md))

![PatchCore heatmaps on VisA circuit boards](docs/design/screenshots/vision-visa-pcb-heatmaps.png)

## How it is engineered

- **Tests at every level:** 228 Python unit and contract tests, 25 dashboard tests, 21 end-to-end
  tests against the running stack (fault injection through Modbus, broker permissions, sign-in and
  roles, clock-skew handling), and an LLM evaluation set for the assistant.
- **CI on every pull request** ([workflow](.github/workflows/ci.yml)): lint, strict type checks,
  tests, the full stack started in CI for integration tests, container image builds,
  dependency and image vulnerability scans, and a secret scan.
- **Security** ([threat model](docs/security/threat-model.md)): sign-in with roles on every API.
  Each service has its own broker login, limited to its own topics. Secrets are generated per
  clone and never committed. Containers run as non-root with read-only filesystems and no Linux
  capabilities. The agent's tools are least-privilege, its writes need human approval, tool
  output is treated as untrusted (prompt injection), chats are rate-limited with a daily cap on
  the API bill, and every step is audited with secrets redacted.
- **Reliability:** adapters reconnect by themselves (measured: 18 s after the simulator came back),
  stale data is flagged rather than shown as fresh, queues are bounded, bad messages are rejected
  without crashing anything, and clock jumps on the edge host are handled.
- **Decisions are written down:** [19 ADRs](docs/adr/README.md) record the options that were
  considered, why one was chosen, and what would make us switch.

## Repository map

| Path | What lives there |
|---|---|
| `services/simulator` | Motor physics and faults; serves MQTT, Modbus TCP and OPC UA; fault-injection API |
| `services/device-layer` | Edge layer: protocol adapters, device registry, buffered writes, republishing |
| `services/feature-service` | 60 s window features from the reading stream |
| `services/ml-service` | Anomaly, fault class, severity, RUL, health score, SHAP explanations |
| `services/api-gateway` | REST API with sign-in and roles, for the dashboard and the agent |
| `services/mcp-server` | MCP server: plant tools for AI agents, read and propose-only write |
| `services/agent` | The assistant: Claude or Gemini with MCP tools, bounded, rate-limited and audited |
| `services/cmms` | Mock CMMS: spare parts, tickets, schedules, prescription rules |
| `services/vision-service` | Simulated inspection camera and defect model |
| `frontend/` | React + TypeScript dashboard |
| `libs/common` | Shared reading schema, storage access, features, logging |
| `ml/` | Training pipeline, versioned models with model cards, benchmarks |
| `contracts/` | JSON Schemas generated from the code |
| `deploy/` | Dockerfile, Compose stack, broker config, device registry, CMMS data |
| `tests/` | Contract, integration and LLM-evaluation tests |
| `docs/` | ADRs, threat model, runbooks, demo script, design screenshots |

### Developer commands

```sh
make help              # every target, with a one-line description
make sync              # install the Python workspace (needed for the commands below)
make check             # Python: lint, strict type check, unit and contract tests
make ui-check          # dashboard: lint, type check, tests, production build
make test-integration  # end-to-end tests against the running stack
make train             # retrain the motor models from simulated run-to-failure episodes
make benchmark-cmapss  # RUL benchmark on NASA C-MAPSS (downloads 12 MB)
make benchmark-vision  # PatchCore on real VisA photos (downloads 1.9 GB, ~30 min on CPU)
make eval-llm          # assistant evaluation questions (calls the API: costs a little)
```

## Documentation

**[Documentation hub](docs/README.md)**: everything, grouped by what you want to do.

- [docs/architecture.md](docs/architecture.md): services, data flow, MQTT topics, REST API, assistant tools, trust boundaries
- [docs/adr/](docs/adr/README.md): architecture decisions. Start with [ADR-008](docs/adr/008-prototype-scope.md), the scope.
- [docs/security/threat-model.md](docs/security/threat-model.md): STRIDE threat model per trust boundary
- [docs/runbooks/README.md](docs/runbooks/README.md): what to do when something goes wrong
- [docs/demo.md](docs/demo.md): demo script
- [docs/STATUS.md](docs/STATUS.md): what works, verified when, and what is next

Not in this prototype (see ADR-008): TLS between services, OPC UA certificate security,
Kubernetes, distributed tracing, load tests.
