# ADR-002: Eclipse Mosquitto as the MQTT broker

Status: accepted
Date: 2026-11-29
Decision owner: project owner (asked "is it good?", accepted the recommendation)

## Context

MQTT is the message bus between the edge and core layers (see ADR-007). We need
TLS and mTLS, per-client credentials and per-topic ACLs (least privilege per device),
bridging from an edge broker to a core broker with store-and-forward, and a small footprint
on the edge node. One broker node per site is enough for this project.

Concepts: an **ACL** (access control list) states which client may read or write which
topics. **mTLS** means the client also proves its identity with a certificate. A **bridge**
forwards selected topics from one broker to another and queues them while the link is down.
**Clustering** means several broker nodes acting as one for high availability.

## Options considered

| Label | Option | License | Pros | Cons |
|---|---|---|---|---|
| Best-quality | EMQX 5.9+ | BSL 1.1 (source-available; each version converts to Apache 2.0 after 4 years) | Clustering, built-in JWT and HTTP authentication, rule engine, dashboard, Prometheus metrics | Clusters of more than one node need a license file; hosting or embedding restrictions need legal review; heavier (Erlang VM) |
| **Balanced (chosen)** | Eclipse Mosquitto ≥ 2.1.4 with the dynamic-security plugin | EPL-2.0 / EDL-1.0 | Tiny footprint; TLS and mTLS; per-client credentials; ACLs changeable at runtime; native bridging; most widely used | Single node only, no clustering; no rule engine |
| Simplest | Mosquitto with a static password file and ACL file | EPL-2.0 / EDL-1.0 | About ten lines of configuration | Credential changes need a restart; doesn't scale to many devices |
| Also checked | HiveMQ CE 2026.5 | Apache 2.0 | Complete MQTT 5 | Authentication and ACLs need extensions; clustering is Enterprise-only |
| Also checked | NATS 2.15 | Apache 2.0 | Strong messaging plus JetStream persistence | MQTT is secondary (3.1.1 only, maintainers won't accept MQTT 5 work); a 2026 CVE in its MQTT code |

## Decision

Eclipse Mosquitto, **pinned by image digest to version 2.1.4 or later**. M0 uses the static
password and ACL files (the simplest configuration). M1 adds TLS, mTLS for devices and the
dynamic-security plugin (the balanced configuration). The websockets listener stays disabled
unless a later ADR needs it.

## Why this (and not the alternatives)

- Not EMQX: our design runs one broker per site, so clustering (EMQX's main advantage)
  isn't needed. Its BSL license adds legal review for a company project and gains us
  nothing we need.
- Not just the simplest configuration: per-device credentials that can rotate without a
  restart matter once device onboarding exists (M2). Starting with static files in M0 is
  fine because moving to dynamic security changes configuration only, not code.

## Security note

CVE-2026-110486 (CVSS 9.8) is an unauthenticated remote code execution bug in Mosquitto's
websockets listener, affecting 2.1.0–2.1.2. It is fixed in 2.1.3, and the maintainer recommends
2.1.4. This is why we pin a known-good version by digest, keep websockets off, and scan images in CI.

## When to revisit

- We need high availability (several broker nodes with automatic failover), very large
  connection counts, or a server-side rule engine. Cost: about 1–3 days. Clients use only
  standard MQTT, so code doesn't change; we would redo the authentication, ACL and
  certificate configuration.

## Consequences

- Good: small, secure, well understood; the edge-to-core bridge is built in.
- Bad: the core broker is a single point of failure. That is accepted for this project and
  documented in the runbook; services must reconnect with backoff (a reliability requirement anyway).
- Follow-up: MQTT client library choice (aiomqtt or paho-mqtt) is part of M0 and needs a
  license check.

## References

- Mosquitto 2026 releases: https://mosquitto.org/2026/
- CVE-2026-110486 advisory: https://www.openwall.com/lists/oss-security/2026/11/17/14
- EMQX license FAQ: https://www.emqx.com/en/content/license-faq
- HiveMQ CE 2026.5: https://www.hivemq.com/changelog/hivemq-ce-2026-5-released/
- NATS MQTT 5 discussion: https://github.com/nats-io/nats-server/discussions/8362
