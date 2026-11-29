# Threat model (prototype scope, STRIDE)

Last reviewed: 2026-11-29. Scope: the Compose stack on one host (ADR-008). Update this page when a
trust boundary or an external interface changes.

**STRIDE** is a checklist of what can go wrong at each boundary:
- **S**poofing: pretending to be someone else;
- **T**ampering: changing data;
- **R**epudiation: denying an action;
- **I**nformation disclosure: data leaking;
- **D**enial of service: making it unavailable;
- **E**levation of privilege: getting rights you shouldn't have.

## Trust boundaries

```
 browser ──(1)──► dashboard/nginx ──► api-gateway ──► agent ──► mcp-server ──► cmms / api / ml
                                         │                 └──(4)──► Anthropic API (internet)
 devices ──(2)──► mosquitto / modbus / opcua ──► device-layer ──(3)──► core services, InfluxDB
```

| # | Boundary | Main threats | Controls in place | Known gaps (accepted for the prototype) |
|---|---|---|---|---|
| 1 | Browser → dashboard/API | S: stolen or forged session. T/E: CSRF, privilege escalation. I: XSS stealing data | Sign-in with Argon2 hashes; JWT (HS256 only, expiry) in an HttpOnly SameSite=Strict cookie; CSRF header on writes; roles (operator < maintenance < admin); login rate limit; CSP `default-src 'self'`; all text rendered as text (no innerHTML); only 127.0.0.1 ports published | No TLS (cookie `Secure` off); demo users in a file; no MFA or SSO (OIDC is the upgrade path, ADR-016) |
| 2 | Devices → edge | S: rogue device publishing. T: malformed or oversized payloads. D: flooding | MQTT: no anonymous access, a login per service, topic ACLs (least privilege); payload validation, size limit, topic/device-ID match; bounded buffers | Modbus and OPC UA are unauthenticated (OPC UA security mode None), kept on the internal network (ADR-009); no MQTT TLS |
| 3 | Edge → core services and database | T: forged readings or predictions. I: database access | Per-service MQTT users and ACLs; InfluxDB admin token generated per clone; services reach the database only on the internal network | One InfluxDB token shared by the writers; no mTLS between services |
| 4 | Assistant (LLM) → tools | E: prompt injection triggering actions. I: leaking data or secrets to the model provider. D: cost runaway | Tool allowlist by permission level; **writes become proposals a person approves** (ADR-014); tool output labelled as untrusted; max 6 tool rounds; rate limit; max tokens; refusal fallbacks; redacted audit log (proposals and decisions name the approver); MCP and CMMS behind bearer tokens | Plant data is sent to Anthropic when the assistant is used (key is optional); audit log is a file, not tamper-evident |

## Secrets

All secrets are generated per clone by `make env` into `.env` and `secrets/`. Both are gitignored
and checked by gitleaks in pre-commit and CI. Images contain no secrets. Rotation: delete the line
in `.env` (or the file in `secrets/`), run `make env`, then `make up`. Sessions signed with the old
JWT secret become invalid at once.

## Supply chain

- Dependencies pinned (`uv.lock`, `package-lock.json`); base images and GitHub Actions pinned by digest or SHA.
- Trivy scans every image for fixable HIGH/CRITICAL CVEs, and `npm audit` runs in CI.
- Model bundles are loaded only if their SHA-256 matches the model card.
