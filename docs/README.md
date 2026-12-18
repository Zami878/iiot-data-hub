# Documentation

Everything written about the IIoT Data Hub, grouped by what you want to do. The
[project README](../README.md) is the short version: what it does, results, and how to run it.

## Start here

| If you want to… | Read | Time |
|---|---|---|
| See it working | [Live demo](https://172-198-164-178.sslip.io) (sign-in details are shared with reviewers) or the [demo video](https://github.com/Zami878/iiot-data-hub/releases/tag/v1.0.0) | 4 min |
| Understand the scope | [ADR-008: a complete prototype, not a production system](adr/008-prototype-scope.md) | 5 min |
| Understand how it fits together | [Architecture](architecture.md) | 10 min |
| Run it on your machine | [README: Run it on your machine](../README.md#run-it-on-your-machine) | 15 min |
| Present it | [Demo script](demo.md) | 10 min |
| Know what works and what is next | [Status](STATUS.md) | 5 min |

## Design

- [Architecture](architecture.md): services, data flow, MQTT topics, APIs, assistant tools, trust boundaries.
- [Architecture decision records](adr/README.md): 19 ADRs. Each one lists the options considered
  (best-quality, balanced, simplest), why one was chosen, and what would make us switch.
- [Contracts](../contracts/README.md): JSON Schemas for readings, features and predictions.
- [Reference architecture](architecture/reference-architecture.png): the diagram this project
  started from (a side reference, not a spec).

## Security

- [Threat model](security/threat-model.md): STRIDE per trust boundary, controls in place, and the
  gaps accepted for a prototype.
- Highlights: sign-in with roles, per-service broker logins with topic ACLs, secrets generated per
  clone, hardened containers, and an assistant whose writes need human approval
  ([ADR-014](adr/014-prescriptions-and-approval.md), [ADR-016](adr/016-login-and-roles.md)).

## Operations

- [Runbooks](runbooks/README.md): what you see, why, and what to do (sign-in, stale data,
  missing predictions, InfluxDB recovery, clock jumps, the assistant).
- [Deploying to a cloud VM with HTTPS](deploy-cloud.md): how the live demo is hosted.
- [CI workflow](../.github/workflows/ci.yml): lint, strict types, unit, contract and integration
  tests, image builds, vulnerability and secret scans on every pull request.

## Machine learning

- Motor models: [model card](../ml/models/v1/model_card.json), [ADR-010](adr/010-ml-stack.md),
  [ADR-011](adr/011-analytics-pipeline.md).
- Benchmarks on real public data:
  [NASA C-MAPSS (RUL)](../ml/benchmarks/cmapss/README.md),
  [VisA circuit boards](../ml/benchmarks/vision-visa/README.md),
  [MVTec AD](../ml/benchmarks/vision-mvtec/README.md).
- Vision: [ADR-015](adr/015-vision.md) (live, synthetic images) and
  [ADR-018](adr/018-real-image-vision.md) (PatchCore on real photos).

## API reference

With the stack running, the gateway serves interactive OpenAPI docs at
<http://127.0.0.1:8000/docs>. The endpoints are summarised in [Architecture](architecture.md#rest-api).
