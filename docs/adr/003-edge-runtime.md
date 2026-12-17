# ADR-003: Own lightweight edge runtime (the Device Layer)

Status: accepted (no specific platform was required; we build our own)
Date: 2026-11-29
Decision owner: project owner (asked "is it good?", accepted the recommendation)

## Context

The brief says: "Develop industrial communication protocols on an edge platform." We need
something on the edge node that connects to devices over Modbus TCP, OPC UA and MQTT,
normalises readings into one schema, survives network loss by buffering, and forwards data
to the core.

Concept: an **edge runtime** is software on a device near the machines that deploys and
updates apps, connects to devices over their protocols, buffers data while offline, and
syncs with the cloud. Some are frameworks you build inside; others are agents controlled
from a vendor cloud.

## Options considered

| Label | Option | License | Pros | Cons |
|---|---|---|---|---|
| Best-quality | EdgeX Foundry 4.0 "Odesa" LTS (4.0.2 "Palau", June 2026; supported to March 2027) | Apache 2.0 | Vendor-neutral and industrial; ready-made device services; device profiles; security services | About 10 Go microservices plus PostgreSQL; steep learning curve; its device services hide the protocol work the brief asks us to build |
| **Balanced (chosen)** | Our own Python Device Layer: protocol adapters behind one interface, register maps as YAML config, a local disk buffer, Mosquitto bridge for store-and-forward. Borrows EdgeX concepts (device profiles, normalised readings). | Ours | Matches "develop protocols"; the protocol work stays visible; small footprint; runs under Compose or k3s on an edge node | We build reconnect, buffering and onboarding ourselves; no fleet management or over-the-air updates |
| Simplest | The same Device Layer without buffering, in the same Compose stack as the core | Ours | Fastest | No real edge story; data is lost when the core is down |
| Also checked | Eclipse Kura 5.6.2 | EPL-2.0 | Mature gateway with Modbus and OPC UA drivers | Java/OSGi; poor fit with ADR-001 |
| Also checked | Azure IoT Edge 1.6 LTS (1.5 LTS ended 2026-11-10) | MIT | Strong in Azure shops | Needs an Azure IoT Hub subscription; cloud lock-in; real cloud integration is a non-goal |
| Also checked | AWS Greengrass v2.17 / nucleus lite 2.5.1 | Apache 2.0 | Nucleus lite uses under 5 MB of RAM | Needs AWS IoT Core; lock-in |

## Decision

Build our own lightweight Device Layer, designed so its adapters could later be repackaged
as EdgeX device services or Greengrass components.

## Why this (and not the alternatives)

- Not EdgeX: it is the most complete open edge platform, but it would replace the very
  work the brief asks us to *develop*, and it adds about ten services to operate.
- Not the simplest version: without buffering and an explicit edge/core boundary
  (ADR-007), "edge platform" becomes just a label. Buffering also gives us a failure-injection
  story (kill the core broker, prove no data is lost).

## Open question (could overturn this cheaply now)

Does "edge platform" in the brief mean a specific product the team uses (EdgeX, Azure IoT Edge,
Greengrass)? It needs confirming with reviewers before M2. If yes, write a new ADR before M2.
M0 and M1 code is unaffected either way, because the canonical schema and everything
downstream stay the same.

## When to revisit

- A reviewer or customer names a platform; many sites need remote deployment and fleet management;
  a customer requires Azure or AWS. Cost: about 1–3 weeks per protocol to repackage adapters.
  Contracts and downstream services are unchanged.

## Consequences

- Good: full control; small footprint; the protocol engineering is demonstrable.
- Bad: we own reconnect, buffering and onboarding code, and its tests.
- Follow-up: D4 (protocol libraries) and D9 (protocol placement) before M2.

## References

- EdgeX releases: https://www.edgexfoundry.org/software/releases/
- EdgeX 4.0 Odesa: https://lfedge.org/edgex-foundry-launches-edgex-4-0-odesa-the-most-secure-and-industry-ready-release-yet/
- Eclipse Kura 5.6.2: https://projects.eclipse.org/projects/iot.kura/releases/5.6.2/review
- Azure IoT Edge version history: https://learn.microsoft.com/azure/iot-edge/version-history
- AWS Greengrass v2.17: https://aws.amazon.com/about-aws/whats-new/2026/04/aws-iot-greengrass-v217/
