# IIoT Data Hub (prototype)

A complete **prototype** of an industrial IoT platform: simulated factory motors speak industrial
protocols, an edge layer collects and normalises their data, and analytics (predictive, prescriptive,
agentic AI, vision) build on top. All data is **simulated**. Scope and limits are in
[ADR-008](docs/adr/008-prototype-scope.md); progress is in [docs/STATUS.md](docs/STATUS.md).

**Current milestone: M1 (industrial protocols).** Three simulated motors, each speaking a different
protocol, are collected by the edge Device Layer, stored in InfluxDB and shown live in the browser.
Faults can be injected on demand.

```
simulator ─ motor-1 ─MQTT──────► mosquitto ─┐
          ─ motor-2 ─Modbus TCP (polled) ───┼─► device-layer ──► influxdb ◄── api-gateway ◄── browser
          ─ motor-3 ─OPC UA (subscribed) ───┘   (adapters, registry,         (REST + page)
  ▲                                              validate, buffer)
  └── fault-injection API (make fault)
```

## Quickstart

Requirements: Docker with Compose v2, GNU Make, Python 3, and [uv](https://docs.astral.sh/uv/).

```sh
make up        # generates local secrets, builds images, starts everything, waits until healthy
```

Then open <http://127.0.0.1:8000> for live values, or <http://127.0.0.1:8000/docs> for the API.

Watch a motor degrade (on the page, vibration climbs over two minutes):

```sh
make fault MOTOR=motor-2 FAULT=bearing_wear RAMP=120   # also: overheating, imbalance, electrical
make repair MOTOR=motor-2
```

```sh
make test-integration   # end-to-end checks against the running stack
make logs               # follow all service logs (JSON)
make down               # stop (keeps data);  make clean  also deletes data
```

## Development

```sh
make sync      # install all Python dependencies from uv.lock
make check     # lint + type check + unit tests (what CI runs first)
uv run pre-commit install   # run the fast checks before every commit
make help      # list all targets
```

| Path | What lives there |
|---|---|
| `libs/common` | Canonical reading schema, InfluxDB access, JSON logging |
| `services/simulator` | Motor physics + faults; serves MQTT, Modbus TCP and OPC UA; fault API |
| `services/device-layer` | Edge layer: MQTT/Modbus/OPC UA adapters, device registry, buffered writes |
| `services/api-gateway` | REST API and the M0 web page |
| `contracts/` | JSON Schemas generated from the code (`make contracts`) |
| `deploy/` | Dockerfile, Compose stack, Mosquitto config, device registry |
| `tests/contract` | Simulator ↔ Device Layer agreement for every protocol |
| `tests/integration` | End-to-end checks against the running stack |
| `docs/adr/` | Architecture decisions: start with ADR-008 |

## Security notes

- Every clone generates its own random MQTT passwords and InfluxDB token (`make env`) into
  `.env` and `secrets/`, both gitignored. Nothing secret is committed.
- The broker rejects anonymous clients; each service has its own login and topic permissions.
- Only the API (8000), Device Layer stats (8001), simulator control API (8002, token required) and
  broker (1883) are published, on 127.0.0.1 only. Modbus and OPC UA stay on the internal network.
- Containers run as non-root, with read-only filesystems and no Linux capabilities.
- Not yet: TLS, OPC UA certificate security and API login (see ADR-008 and ADR-009).
