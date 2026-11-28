# ADR-007: Event-driven data path with an explicit edge/core boundary

Status: accepted
Date: 2026-11-29
Decision owner: project owner (delegated the final call to Claude; to be reviewed with mentor)

## Context

The team's reference diagram (a side reference, not a spec) chains the live data through REST:
the feature service sends features to the API gateway, the gateway forwards them to the ML
service, and the gateway writes readings, features and predictions to InfluxDB. Section 4 of
the project guide follows the same shape. That puts the gateway on the **hot path**: every
reading's journey depends on it, so a slow or down gateway stalls the whole pipeline.

The diagram also mixes edge and cloud in one box, and simulators publish MQTT straight to the
backend, so the industrial protocols (Modbus, OPC UA) that the brief requires never appear.

## Options considered

| Label | Option | Pros | Cons |
|---|---|---|---|
| Best-quality | A streaming platform (Kafka or Redpanda) at the core, with MQTT at the edge bridged into it | Replayable log, consumer groups, high throughput | Another heavy system to run; overkill at our scale |
| **Balanced (chosen)** | MQTT carries raw, features and predictions; a Persister writes them to InfluxDB; the gateway serves only the UI and agents; the edge broker bridges to the core broker | Failures stay contained; services evolve independently; the gateway is off the hot path; reuses the broker we already run | Asynchronous flows are harder to trace; we must handle duplicates and ordering |
| Simplest | Follow the diagram: a REST chain through the gateway | Easy to understand and debug | Tight coupling; the gateway is a bottleneck and single point of failure for data flow |

## Decision

1. **Edge**: simulators expose Modbus TCP, OPC UA and MQTT. The Device Layer polls or subscribes,
   normalises, buffers, and publishes canonical readings to an edge Mosquitto broker, which bridges
   to the core broker (store-and-forward).
2. **Core**: the feature service subscribes to readings and publishes features. The ML service
   subscribes to features and publishes predictions; it also keeps a REST endpoint for on-demand
   inference (for example the agent asking "why"). A Persister subscribes to all of these topics
   and writes them to InfluxDB.
3. **North-facing**: the API gateway reads from InfluxDB and the bus to serve the UI (REST plus a
   live stream) and the agent.
4. **Agent**: MCP tools call the gateway's APIs, never services or the database directly, so
   authorization and audit stay in one place. Write tools pass a deterministic policy or human approval.

**M0 simplification:** a single broker and the Device Layer writing directly to InfluxDB, as the
milestone list describes. The Persister and the edge/core broker split arrive in M1. Moving the
write is a small change because storage access sits behind one module (ADR-005).

## Why this (and not the alternatives)

- Not the REST chain: it makes the gateway a bottleneck for every reading, which conflicts with
  the reliability goals (graceful degradation, backpressure).
- Not Kafka: our message rates (tens of motors, a few Hz) don't justify running another distributed system.

## When to revisit

- We need message replay or rates beyond what one Mosquitto node handles: add Kafka or Redpanda at the core.
  Cost: about 1 week; producers and consumers change transport only.

## Consequences

- Good: each service can fail and restart independently; the gateway stays simple.
- Bad: consumers must be idempotent (deduplicate by device, metric and timestamp); tracing must
  carry context through MQTT (OpenTelemetry, M1).
- Follow-up: MQTT topic taxonomy and QoS per topic in `/contracts` (M1).

## References

- Reference diagram: `docs/architecture/reference-architecture.png`
- Project guide sections 1, 2, 4 and 5.5 (`CLAUDE.md`)
