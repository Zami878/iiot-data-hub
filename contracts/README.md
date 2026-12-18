# Contracts

Versioned JSON Schemas for every message that crosses a service boundary over MQTT. They are
**generated from the code** (the Pydantic models in `libs/common`), so the schema and the code
cannot drift apart:

```sh
make contracts   # regenerate the schemas
```

| Schema | Describes | MQTT topic |
|---|---|---|
| [reading.v1](reading.v1.schema.json) | One measured value from one device at one moment | (inside a batch) |
| [reading-batch.v1](reading-batch.v1.schema.json) | Canonical readings of one device, normally one sample of all its metrics | `iiot/v1/readings/{device_id}` |
| [feature-vector.v1](feature-vector.v1.schema.json) | Statistics of one device over one 60 s window | `iiot/v1/features/{device_id}` |
| [prediction.v1](prediction.v1.schema.json) | The ML service's assessment of one device for one window | `iiot/v1/predictions/{device_id}` |

The version is part of both the schema name and the topic (`iiot/v1/…`), so a breaking change
gets a `v2` alongside `v1` instead of silently changing what consumers receive.

A unit test ([`libs/common/tests/test_contracts.py`](../libs/common/tests/test_contracts.py)) fails
CI if the committed schemas no longer match the code, and the contract tests in
[`tests/contract`](../tests/contract) check that the simulator (producer) and the Device Layer
(consumer) agree on the protocol data. The REST API is described by OpenAPI, served by the
gateway at `/docs` when the stack is running. See also [Architecture](../docs/architecture.md).
