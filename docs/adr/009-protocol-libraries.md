# ADR-009: pymodbus and asyncua for the industrial protocols

Status: accepted
Date: 2026-11-29
Decision owner: project owner (delegated the final call to Claude, see ADR-008 working mode)
Guide refs: D4 (protocol libraries), D9 (protocol placement)

## Context

M1 adds the two industrial protocols named in the brief. Both sides need them: the simulator
must act as a Modbus TCP server and an OPC UA server, and the Device Layer needs clients for both.
The libraries must support asyncio (our services are async), Python 3.14, and be maintained.

Concepts:
- **Modbus TCP** is a simple 1970s-era protocol still everywhere in factories. A device exposes
  numbered 16-bit **registers**; a client polls them ("read 5 input registers starting at 0").
  Registers hold only integers, so values are **scaled**: 52.3 °C is sent as 523 with a scale of 0.1.
  There is no timestamp, no units and no names, so the client needs a **register map** saying
  which register means what.
- **OPC UA** is the modern industrial standard. A server exposes a browsable tree of named
  **nodes** with types, units and timestamps, and clients can **subscribe** so the server
  pushes changes instead of being polled. It also defines security (certificates, users).

## Options considered

| Label | Modbus | OPC UA | Notes |
|---|---|---|---|
| Best-quality | pymodbus | open62541-based (e.g. o6 3.1.1) or a commercial SDK | C core is faster and closer to certified implementations; o6 is a company product with no license stated on PyPI, so unusable without legal review |
| **Balanced (chosen)** | **pymodbus 3.16.2** (BSD-3-Clause, "Production/Stable", Python 3.14 listed, released 2026-11-03) | **asyncua 2.1.0** (LGPL-3.0+, released 2026-10-06, repository active today) | Both pure Python and asyncio-native; each provides client *and* server, so the simulator and Device Layer use the same library |
| Simplest | pyModbusTCP 0.3.1 (MIT) | asyncua | pyModbusTCP is synchronous and has only a basic server; no gain over pymodbus |

Verified on 2026-11-29: both chosen libraries install and import in our uv workspace on Python 3.14.

## Decision

- Modbus TCP: **pymodbus** for the simulator's server and the Device Layer's client.
- OPC UA: **asyncua** for the simulator's server and the Device Layer's client (subscriptions).
- **D9 (placement)**: as in ADR-007, protocols enter at the Device Layer. Each protocol is an
  adapter behind the `Adapter` interface; register maps and node IDs live in a YAML device registry,
  not in code. Everything after the adapter sees only canonical `Reading`s.

## Why this (and not the alternatives)

- Not open62541/o6: unclear licensing, and performance isn't our bottleneck at a few readings per second.
- Not pyModbusTCP: synchronous, and we'd still need pymodbus for a realistic server.
- asyncua is marked "Beta", but it is the standard pure-Python OPC UA library and is actively released.

## Licensing note

asyncua is LGPL-3.0+. Using it unmodified as a library (as we do) carries no obligation for our
own code; obligations apply only if we distribute a *modified* asyncua. Acceptable for an internal
prototype; flag to legal before any external distribution.

## Security note (prototype scope, ADR-008)

The OPC UA server runs with security mode **None** in M1, reachable only inside the Compose
network (not published to the host). OPC UA certificate security (Basic256Sha256) is a stretch goal,
recorded in the threat model. Modbus TCP has no security at all by design; real plants isolate it
on a separate network, which the Compose network imitates.

## When to revisit

- Many devices or high polling rates exhaust a Python adapter: move that adapter to open62541 or
  Go. Cost: about a week per protocol; contracts unchanged.
- A customer requires certified OPC UA security: enable asyncua's Basic256Sha256 with certificates
  (days), or move to a certified SDK.

## Consequences

- Good: one library per protocol on both sides; tests can run a real server in-process.
- Bad: two more dependencies with large APIs; pymodbus has renamed APIs between 3.x releases, so pin
  and test before upgrading.
- Follow-up: register-map and node configuration in the Device Layer registry (M1).

## References

- pymodbus on PyPI: https://pypi.org/project/pymodbus/ · releases: https://github.com/pymodbus-dev/pymodbus/releases
- asyncua on PyPI: https://pypi.org/project/asyncua/ · repository: https://github.com/FreeOpcUa/opcua-asyncio
- o6 on PyPI: https://pypi.org/project/o6/
- pyModbusTCP on PyPI: https://pypi.org/project/pyModbusTCP/
