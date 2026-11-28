# ADR-014: Rule-based prescriptions, a mock CMMS, and human approval for every write

Status: accepted
Date: 2026-11-29
Decision owner: project owner (delegated to Claude, ADR-008 working mode)
Guide refs: M5/M6 of the original roadmap (phases 2 and 3 of the reference diagram), section 5.1

## Context

Predictions say *what is wrong*; maintenance needs *what to do*: which actions, which spare parts,
whether they are in stock, how long the motor will be down, and a ticket to make it happen. The
reference diagram's phases 2 and 3 have agents enrich prescriptions with inventory and create
tickets. The guide is explicit: "write actions require explicit policy or human approval, and are
logged"; "the LLM explains and proposes, rules and policy decide". Real ERP/CMMS integrations are a
non-goal, so we mock them behind the interface a real one would have.

Concepts:
- **Prescriptive maintenance**: turning a diagnosis into a recommended action with timing and parts.
- **CMMS (Computerised Maintenance Management System)**: the system of record for work orders
  ("tickets"), schedules and spare parts.
- **Human in the loop**: the AI may *propose* a change; a person *approves* it before anything happens.

## Options considered

| Label | Option | Pros | Cons |
|---|---|---|---|
| Best-quality | ML-ranked prescriptions learned from past work orders; real CMMS (e.g. an open-source one) integrated; policy engine (e.g. OPA) deciding which writes need approval | Learns from history; production-grade integration | No historical work orders exist; heavy to run; far beyond the prototype scope |
| **Balanced (chosen)** | **Rule table** (versioned YAML) maps fault + severity + time-to-failure to actions, parts and downtime; a small **mock CMMS service** (inventory, tickets, schedules) in SQLite behind a REST API; **every write proposed by the assistant waits for a person to approve it** in the dashboard | Transparent, testable, explainable rules; same interface a real CMMS would get; no AI-initiated change without a human | Rules must be maintained by hand; approval is not tied to a logged-in user until M6 |
| Simplest | Hard-coded advice text per fault; no tickets | Trivial | Doesn't cover the brief's phases 2 and 3 |

## Decision

- **`cmms` service** (mock enterprise system, internal only, service token):
  - parts catalogue and stock seeded from `deploy/compose/cmms/parts.yaml`;
  - tickets with status `open → scheduled → in_progress → done`, or `cancelled`;
  - schedules;
  - `POST /prescriptions/evaluate`, which applies the rule table to a prediction and checks stock.
  - Storage: SQLite on a volume (one writer, tiny data).
- **Rule table** `deploy/compose/cmms/prescriptions.yaml` (version-stamped). Urgency comes from
  time-to-failure, **not** from the model's confidence alone: under 4 h means urgent, under 24 h high,
  under 7 days medium, otherwise low.
- **Gateway**: `GET /api/v1/motors/{id}/prescription`, `GET /api/v1/tickets`, and the proposal
  endpoints below.
- **MCP tools**: read tools `get_prescription`, `check_parts`, `list_tickets`; write tools
  `create_ticket` and `schedule_maintenance`, marked as writes.
- **Agent approval policy**: when the model calls a write tool, the agent **does not run it**. It
  records a *proposal* (tool, arguments, motor, who/what asked, timestamp), tells the model it awaits
  approval, and returns the proposal to the user. `POST /proposals/{id}/approve` runs the tool exactly
  as proposed; `reject` discards it. Proposals expire after 30 minutes. Every step is audited.
- **Dashboard**: a Maintenance view (prescription per motor, tickets, stock) and approve/reject buttons
  on proposals in the Assistant view.

## When to revisit

- Work-order history accumulates: learn prescription ranking from it (the rule table becomes the fallback).
- A real CMMS is chosen: implement the same REST interface as an adapter; nothing else changes.
- Users log in (M6): record the approver's identity and restrict approval to the maintenance role.

## Consequences

- Good: the assistant can draft real work, but nothing changes without a person; rules are reviewable in Git.
- Bad: until M6 adds login, anyone who can open the dashboard can approve (acceptable on 127.0.0.1 only).
