# IIoT Data Hub (prototype)

A complete **prototype** of an industrial IoT platform: simulated factory motors speak industrial
protocols, an edge layer collects and normalises their data, and analytics (predictive, prescriptive,
agentic AI, vision) build on top. All data is **simulated**. Scope and limits are in
[ADR-008](docs/adr/008-prototype-scope.md); progress is in [docs/STATUS.md](docs/STATUS.md).

**Current milestone: M0 (walking skeleton).** Simulated motors → MQTT → Device Layer → InfluxDB →
API → live web page.

```
simulator ──MQTT──► mosquitto ──MQTT──► device-layer ──► influxdb ◄── api-gateway ◄── browser
(3 motors)          (auth + ACLs)       (validate,                     (REST + page)
                                         normalise, buffer)
```

## Quickstart

Requirements: Docker with Compose v2, GNU Make, Python 3, and [uv](https://docs.astral.sh/uv/).

```sh
make up        # generates local secrets, builds images, starts everything, waits until healthy
```

Then open <http://127.0.0.1:8000> for live values, or <http://127.0.0.1:8000/docs> for the API.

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
| `services/simulator` | Motor physics model; publishes device-native MQTT telemetry |
| `services/device-layer` | Edge layer: protocol adapters, validation, buffered writes |
| `services/api-gateway` | REST API and the M0 web page |
| `contracts/` | JSON Schemas generated from the code (`make contracts`) |
| `deploy/` | Dockerfile, Compose stack, Mosquitto config |
| `docs/adr/` | Architecture decisions: start with ADR-008 |

## Security notes

- Every clone generates its own random MQTT passwords and InfluxDB token (`make env`) into
  `.env` and `secrets/`, both gitignored. Nothing secret is committed.
- The broker rejects anonymous clients; each service has its own login and topic permissions.
- Only the API (8000), Device Layer stats (8001) and broker (1883) are published, on 127.0.0.1 only.
- Containers run as non-root, with read-only filesystems and no Linux capabilities.
- Not yet: TLS and API login (planned, see ADR-008).
