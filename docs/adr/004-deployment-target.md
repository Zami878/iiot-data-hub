# ADR-004: Compose locally, Kustomize on kind and k3s later

Status: accepted (depth reduced by ADR-008: Kubernetes is a stretch goal)
Date: 2026-11-29
Decision owner: project owner

## Context

The definition of done requires one command to start the full stack locally (`make up`) and
a documented path that deploys it to a Kubernetes-style environment, with CD to staging.
No company cluster has been identified yet.

Concepts:
- **Kubernetes** runs containers across machines and restarts or reschedules them when they fail.
- **k3s** is a lightweight Kubernetes distribution designed for edge devices.
- **kind** runs a throwaway Kubernetes cluster inside Docker, which is useful on a laptop and in CI.
- **Helm** packages Kubernetes YAML as templated "charts".
- **Kustomize** takes plain YAML and applies per-environment patches ("overlays"); it is built into `kubectl`.
- **GitOps** means a controller in the cluster (Argo CD or Flux) applies whatever is in git,
  so deploying is a commit and rolling back is a revert.

## Options considered

| Label | Option | Pros | Cons |
|---|---|---|---|
| Best-quality | Helm 4 charts plus GitOps (Argo CD 3.x or Flux 2.8) to a managed staging cluster; k3s on the edge | What mature teams run; full audit trail; one-command rollback | Needs a real cluster; much more setup and running cost |
| **Balanced (chosen)** | Docker Compose for local work from M0; Kustomize for our services at M8, deployed to kind in CI and k3s for staging and edge; Helm only to install third-party charts; GitOps decided at M8 | Meets the definition of done; plain YAML, less to learn; kind is already installed and maintained by Kubernetes SIGs | Two sets of deployment files (Compose and manifests) can drift |
| Simplest | Compose only, everywhere | One format | **Fails the definition of done** (no Kubernetes path); no self-healing or rolling updates |

## Decision

Compose for local development and CI smoke tests from M0. At M8, Kustomize bases and overlays
for our services, tested on kind in CI and deployed to a k3s node as staging and edge. Helm 4
only for third-party charts. GitOps (most likely Flux) gets its own ADR at M8.

## Why this (and not the alternatives)

- Not best-quality now: Kubernetes before M8 slows every iteration and has no staging cluster to
  target yet. GitOps can be added on top of Kustomize later without rework.
- Not Compose-only: it fails the project's definition of done.
- Kustomize over Helm for our own services: plain YAML is easier to read and review, and we are
  not distributing charts to other teams.
- k3d was considered for local clusters, but no 2026 release could be confirmed, so kind
  (actively released, v0.33 installed) is used instead.

## Rules that keep the two sets of deployment files from drifting

- All configuration comes from environment variables; nothing environment-specific is baked into images.
- Both Compose and Kustomize use the same images, built once in CI.
- Health and readiness endpoints exist from M0, so Kubernetes probes need no code changes.

## When to revisit

- The company provides a shared cluster: add GitOps. Cost: about 1–2 days, additive.
- Other teams need to install the stack: convert to a Helm chart. Cost: about 2–3 days.

## Consequences

- Good: fast local loop now; a credible Kubernetes story later.
- Bad: Compose and manifests must both be maintained from M8.
- Follow-up: where "staging" lives (a local k3s node or a company environment) is an open question.

## References

- K3s 1.37 release: https://docs.k3s.io/blog/2026/09/10/K3s-1.37-release
- kind releases: https://github.com/kubernetes-sigs/kind/releases
- Helm 4 released: https://helm.sh/blog/helm-4-released
- Helm 3 end of life: https://helm.sh/blog/helm-v3-end-of-life
- Flux 2.8 GA: https://fluxcd.io/blog/2026/02/flux-v2.8.0/
