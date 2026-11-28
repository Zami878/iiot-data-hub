# ADR-011: Analytics pipeline over MQTT (readings → features → predictions)

Status: accepted (refines ADR-007)
Date: 2026-11-29
Decision owner: project owner (delegated to Claude, ADR-008 working mode)

## Context

ADR-007 chose an event-driven data path: services exchange data as MQTT messages, and the API
gateway stays off the hot path. M2 is where that design lands. Three questions remain open:
1. the topic names and message shapes;
2. how features are computed;
3. who writes features and predictions to InfluxDB. ADR-007 proposed a separate Persister service.

## Options considered (for persistence)

| Label | Option | Pros | Cons |
|---|---|---|---|
| Best-quality | A Persister service subscribes to every topic and is the only database writer | One place for batching, retries, schema | One more service to build, deploy and monitor |
| **Balanced (chosen)** | Each producer writes its own output through the shared `InfluxStore` + `BufferedWriter` (already tested in the Device Layer) and also publishes it on MQTT | No new service; the buffering code is reused, not rewritten | Three writers instead of one; the database schema lives in the shared library |
| Simplest | Feature and ML services query InfluxDB on a timer instead of using MQTT | No new topics or ACLs | Polling delay; database becomes the bottleneck; contradicts ADR-007 |

## Decision

**Topics** (versioned, so a breaking change gets `v2` alongside `v1`):

| Topic | Producer | Consumers | Payload (schema in `/contracts`) |
|---|---|---|---|
| `devices/{id}/telemetry` | MQTT devices | Device Layer | device-native (unchanged) |
| `iiot/v1/readings/{id}` | Device Layer | Feature service | `ReadingBatch`: canonical readings of one device sample |
| `iiot/v1/features/{id}` | Feature service | ML service | `FeatureVector` |
| `iiot/v1/predictions/{id}` | ML service | API gateway (live view, M2c) | `Prediction` |

All QoS 1; no retained messages, except predictions, which are retained so a new subscriber
immediately sees each motor's latest state. Every service has its own MQTT user and an ACL
granting only its own read/write topics.

**Features:** a 60-second sliding window per device, emitted every 10 seconds. Per metric: mean,
standard deviation, min, max and slope (linear trend per minute); for vibration also RMS, peak-to-peak
and kurtosis. The code lives in `iiot_common.features` and is pure Python, so the training pipeline
and the live service run **exactly the same code**. This avoids "train/serve skew": a model trained
on features computed one way and served features computed another way.

No FFT bands: the guide lists them, but they need the raw vibration waveform (kHz). Our sensors
report 1 Hz RMS values, where an FFT is meaningless. That is recorded here rather than faked.

**Persistence:** producers write their own outputs (tables `features`, `predictions`); the Device
Layer keeps writing `readings`. The Persister from ADR-007 is deferred.

## When to revisit

- Many writers cause write contention or duplicated retry logic: introduce the Persister (about two days).
- Real vibration waveforms become available: add FFT band features (a feature-schema version bump).

## Consequences

- Good: every stage can be tested and restarted alone; the ML service never touches the Device Layer.
- Bad: more topics and ACL entries to maintain; mitigated by contract tests per topic.
