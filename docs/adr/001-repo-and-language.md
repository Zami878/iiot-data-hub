# ADR-001: Python monorepo on a uv workspace

Status: accepted
Date: 2026-11-29
Decision owner: project owner (delegated the final call to Claude after reviewing the options; to be reviewed with mentor)

## Context

The system has about ten services (simulator, device layer, feature service, gateway,
ML service, MCP server, agents, mocks, vision, frontend). They share contracts: the
canonical reading schema, the prediction schema and the MQTT topic taxonomy. One engineer
builds it, and that engineer is rebuilding hands-on coding skills. The guide defaults to Python.

## Options considered

| Label | Option | Pros | Cons |
|---|---|---|---|
| Best-quality | Polyglot monorepo: Go for device layer and gateway, Python for ML and agent, TypeScript for UI | Small fast binaries on the edge; lower memory | Three toolchains for one person; slower delivery and learning |
| **Balanced (chosen)** | Python 3.14 monorepo as a **uv workspace**; TypeScript only for the frontend; ruff, mypy, pytest | One language; best library support for Modbus (pymodbus), OPC UA (asyncua), ML and MCP; one lockfile gives identical versions everywhere | Python uses more memory at the edge than Go; uv is pre-1.0 |
| Simplest | Python with pip and a `requirements.txt` per service | Nothing new to learn | Versions drift between services; slower, less reproducible builds |

**Concept: uv workspace.** A workspace is one repository holding several Python packages
(one per service plus shared libraries), each with its own `pyproject.toml`, but sharing
**one lockfile** (`uv.lock`) at the root. Every service then resolves to exactly the same
version of every dependency, a shared library such as `libs/common` can be imported by
each service without publishing it anywhere, and `uv sync` sets everything up with one command.
Each service's Docker image still installs only that service's own dependencies.

## Decision

Python 3.14 for all backend services, organised as a uv workspace. TypeScript for the
frontend only. Tooling: ruff (lint and format), mypy (type checks), pytest (tests).

Python 3.14 rather than 3.15: industrial and ML libraries usually lag a new Python release
by months, and 3.14 is the version installed locally.

## Why this (and not the alternatives)

- Not polyglot: the cost of three toolchains falls entirely on one person, and we have no
  measurement yet showing Python is too slow anywhere. Rewriting one service later is cheap
  because the contracts sit in `/contracts`, not in the code.
- Not plain pip: reproducible builds are part of "production-ready", and uv gives them at
  almost no cost while also being much faster in CI.

## When to revisit

- Load tests show the Python device layer cannot keep up on a constrained edge node:
  rewrite **that one service** in Go. Cost: about 1–2 weeks; contracts unchanged.
- uv becomes unmaintained or breaks compatibility: `pyproject.toml` is a standard
  (PEP 621), so moving to Poetry or pip-tools costs about a day.

## Consequences

- Good: one lockfile, one test command, shared schema code, fast CI.
- Bad: Python memory footprint at the edge must be measured and documented (M2/M8).
- Follow-up: pin the uv version in CI and in Dockerfiles.

## References

- uv releases: https://github.com/astral-sh/uv/releases (0.13.x seen, October 2026)
- uv workspaces: https://docs.astral.sh/uv/concepts/projects/workspaces/
- Python 3.15 release candidate (3.15.0 scheduled 2026-10-01): https://discuss.python.org/t/python-3-15-0-candidate-2-is-here/108841
