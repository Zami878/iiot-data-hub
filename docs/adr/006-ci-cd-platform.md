# ADR-006: GitHub Actions, GHCR and cosign

Status: accepted (depth reduced by ADR-008: signing, SBOM and CD are stretch goals)
Date: 2026-11-29
Decision owner: project owner (delegated the final call to Claude; to be reviewed with mentor)

## Context

CI must run on every PR: lint, type checks, tests, image builds, vulnerability scans, secret
scans, an SBOM and signed images. Where the repo will finally live (a personal GitHub account
or an Incedo organisation) is still open. The project owner already uses GitHub (`gh` is installed).

Concepts:
- An **SBOM** (software bill of materials) lists every component inside an image, so you can
  answer "are we affected by CVE X?".
- **Image signing** proves an image came from our CI and wasn't altered.
- **Keyless signing** (Sigstore) signs with a short-lived certificate tied to the CI run's identity,
  so there is no long-lived private key to leak. Signatures are recorded in a public transparency log (Rekor).

## Options considered

| Label | Option | Pros | Cons |
|---|---|---|---|
| Best-quality | GitHub Actions plus SLSA build provenance, keyless cosign, admission policies that verify signatures in the cluster, a merge queue | Full supply-chain story | Much setup; most of it pays off only at M8 |
| **Balanced (chosen)** | GitHub Actions; images in GHCR; Trivy (vulnerability scan), gitleaks (secret scan) and syft (SBOM) from M0; cosign signing added when images are first pushed | Free for this scale; one place for code, CI and registry; well-documented actions | Tied to GitHub; supply-chain features added gradually |
| Simplest | GitHub Actions running lint and tests only | Five-minute setup | Misses the security half of the definition of done |

## Decision

GitHub Actions for CI and CD, GitHub Container Registry for images. From M0: ruff, mypy,
pytest, image builds, Trivy, gitleaks. Then add syft SBOMs, cosign signing (once images are
pushed to GHCR) and verification before deploy at M8.

**Signing mode, decided when signing is added:** keyless signing writes repository and workflow
identity to Sigstore's **public** transparency log. For a private company repo that may leak
internal names. If the repo is private, sign with a cosign key held in GitHub secrets instead,
or check with the mentor that public log entries are acceptable.

## Why this (and not the alternatives)

- Not best-quality now: admission policies and provenance need a cluster (M8) to be meaningful.
- Not the simplest: security scanning is part of the definition of done and is cheapest to add on day one.

## When to revisit

- The repo moves to GitLab or Azure DevOps (company policy): translate the workflows. Cost: about
  1–2 days, because the real logic lives in Makefile targets, not YAML.
- GitHub Actions minutes become a limit: self-hosted runners.

## Consequences

- Good: CI from the first commit; supply-chain controls grow with the project.
- Rule: workflows call `make` targets, so CI and local runs execute the same commands.
- Follow-up: create the remote repo (needs the owner's decision on location and visibility).

## References

- Sigstore CI quickstart: https://docs.sigstore.dev/quickstart/quickstart-ci/
- GitHub blog on container signing in Actions: https://github.blog/security/supply-chain-security/safeguard-container-signing-capability-actions/
- Docker trusted delivery pipeline: https://docs.docker.com/learn/content/build-a-trusted-delivery-pipeline/
