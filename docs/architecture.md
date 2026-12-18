# Architecture

How the IIoT Data Hub fits together: the services, how data moves, the interfaces between them,
and where the trust boundaries are. Why each piece was chosen is in the
[ADRs](adr/README.md); the overview diagram is in the [README](../README.md#architecture).

## Layers

| Layer | Services | Job |
|---|---|---|
| **Plant (simulated)** | `simulator` | Three motors with physics, noise and four injectable faults. Motor 1 speaks MQTT, motor 2 Modbus TCP, motor 3 OPC UA. |
| **Edge** | `mosquitto`, `device-layer` | Collect from every protocol, map and scale registers, normalise to one reading schema, buffer, flag stale data, republish. ([ADR-003](adr/003-edge-runtime.md), [ADR-007](adr/007-event-driven-data-path.md)) |
| **Analytics** | `feature-service`, `ml-service`, `influxdb` | 60 s feature windows, then fault class, severity, remaining useful life, health score and SHAP explanations. Everything is stored in InfluxDB 3 (14-day retention). ([ADR-010](adr/010-ml-stack.md), [ADR-011](adr/011-analytics-pipeline.md)) |
| **Prescriptive and agentic** | `cmms`, `mcp-server`, `agent` | Rule-based prescriptions with parts and stock; an assistant that reads plant data through MCP tools and proposes tickets a person approves. ([ADR-013](adr/013-llm-and-agent.md), [ADR-014](adr/014-prescriptions-and-approval.md)) |
| **Vision** | `vision-service` | A simulated inspection camera and a defect model with defect location. ([ADR-015](adr/015-vision.md)) |
| **Access** | `api-gateway`, `dashboard` | One REST API with sign-in and roles; a React dashboard. ([ADR-012](adr/012-frontend.md), [ADR-016](adr/016-login-and-roles.md)) |

## A reading's journey

What happens between a bearing starting to wear and a technician approving a work order:

```mermaid
sequenceDiagram
  participant S as Simulator (motor 2)
  participant D as Device Layer
  participant F as Feature Service
  participant M as ML Service
  participant DB as InfluxDB
  participant G as API Gateway
  participant A as Agent + MCP
  participant P as Person (maintenance)

  S->>D: Modbus TCP registers (polled)
  D->>D: scale, validate, mark quality
  D->>DB: raw readings
  D->>F: MQTT iiot/v1/readings/motor-2
  F->>F: 60 s window: RMS, kurtosis, slopes…
  F->>DB: features
  F->>M: MQTT iiot/v1/features/motor-2
  M->>DB: prediction (bearing_wear, health, RUL, top factors)
  P->>G: dashboard shows the alert and prescription
  P->>A: "Why did motor 2 alert, and what should I do?"
  A->>G: read tools (status, trend, prescription, parts)
  A-->>P: answer + proposed ticket
  P->>G: approve (recorded with the approver's name)
  G->>G: ticket created in the CMMS
```

## Services and ports

Ports are published on `127.0.0.1` only. In the cloud deployment, Caddy is the only public entry
point (HTTPS on 443) ([deploy-cloud.md](deploy-cloud.md)).

| Service | Port | Published | Readiness |
|---|---|---|---|
| `dashboard` (nginx + React) | 8080 | yes | `/healthz` |
| `api-gateway` | 8000 | yes | `/readyz` |
| `device-layer` | 8001 | yes (status) | `/readyz`: 503 while any protocol is disconnected |
| `simulator` (fault-injection API) | 8002 | yes, token protected | Modbus and OPC UA stay internal |
| `feature-service` | 8003 | yes (stats only) | |
| `ml-service` | 8004 | yes | |
| `agent` | 8005 | internal | `/readyz`: tools reachable, model configured |
| `mcp-server` | 8006 | internal, bearer token | |
| `cmms` | 8007 | internal, bearer token | |
| `vision-service` | 8008 | internal | |
| `mosquitto` | 1883 | yes | |
| `influxdb` | 8181 | internal | |

## MQTT topics

The topic carries the contract version. Each service has its own broker login, and the
[ACL file](../deploy/compose/mosquitto/acl) grants only the topics it needs; everything else is
denied.

| Topic | Payload | Writer | Reader |
|---|---|---|---|
| `devices/{id}/telemetry` | device-native telemetry | `simulator` | `device-layer` |
| `iiot/v1/readings/{device_id}` | [reading-batch.v1](../contracts/reading-batch.v1.schema.json) | `device-layer` | `feature-service` |
| `iiot/v1/features/{device_id}` | [feature-vector.v1](../contracts/feature-vector.v1.schema.json) | `feature-service` | `ml-service` |
| `iiot/v1/predictions/{device_id}` | [prediction.v1](../contracts/prediction.v1.schema.json) | `ml-service` | |

Schemas are generated from the code and checked in CI ([contracts](../contracts/README.md)).

## REST API

All endpoints are under `/api/v1` and need a signed-in session, except `auth/login`. Roles are
ordered `operator` < `maintenance` < `admin`. Interactive OpenAPI docs: `http://127.0.0.1:8000/docs`.

| Area | Endpoints |
|---|---|
| Sign-in | `POST auth/login`, `POST auth/logout`, `GET auth/me` |
| Plant | `GET overview`, `GET motors`, `GET motors/{id}/latest`, `GET motors/{id}/history`, `GET edge` |
| Analytics | `GET motors/{id}/prediction`, `GET motors/{id}/prescription`, `GET alerts` |
| Maintenance | `GET parts`, `GET tickets` |
| Assistant | `POST agent/chat`, `GET agent/proposals`, `POST agent/proposals/{id}/{approve or reject}` (maintenance) |
| Vision | `GET vision/inspections`, `GET vision/stats`, `GET vision/images/{id}.png`, `POST vision/inspect` (maintenance) |

## Assistant tools (MCP)

The agent can only call tools on this list. Read tools go through the API gateway. The two write
tools never act directly: the agent turns them into **proposals**, and a person with the
`maintenance` role approves or rejects each one.

| Tool | Permission |
|---|---|
| `list_motors`, `get_motor_status`, `get_trend`, `get_model_info`, `get_prescription`, `check_parts`, `list_tickets`, `get_quality_summary` | read |
| `create_ticket`, `schedule_maintenance` | write (proposal + human approval) |

Further limits: at most 6 tool rounds per question, tool output treated as untrusted text,
10 chats per minute, a daily cap, and a redacted audit log of every step.

## Trust boundaries

| Boundary | Main controls |
|---|---|
| Browser → API | Argon2 passwords, signed HttpOnly session cookie, CSRF header on writes, roles, login rate limit, strict CSP |
| Devices → edge | No anonymous MQTT, a login and ACL per service, payload validation and size limits |
| Edge → core | Per-service credentials, database only on the internal network |
| Assistant → tools | Allowlist, proposals instead of writes, untrusted tool output, rate and cost limits, audit log |

Details, threats and accepted gaps: [threat model](security/threat-model.md).

## Failure behaviour

| What fails | What happens |
|---|---|
| A device or protocol drops | Values are marked stale after 10 s; adapters reconnect with backoff (measured: 18 s) |
| InfluxDB is down | The Device Layer buffers writes in memory (bounded) and flushes on recovery |
| A malformed message arrives | It is rejected and logged; nothing crashes |
| The host clock jumps | Feature windows restart; rows dated in the future are ignored |
| No model key | Everything else works; the assistant says it is not configured |

What to do in each case: [runbooks](runbooks/README.md).
