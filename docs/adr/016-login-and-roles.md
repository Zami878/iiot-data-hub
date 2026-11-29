# ADR-016: Login and roles in the API gateway (signed session cookie)

Status: accepted
Date: 2026-11-29
Decision owner: project owner (delegated to Claude, ADR-008 working mode)
Guide refs: D7, section 5.1 (identity and access), ADR-014 follow-up (approver identity)

## Context

Until now anyone who could open the dashboard could read everything and, since M4, approve the
assistant's proposals. The guide asks for authentication and role-based authorisation (operator,
maintenance engineer, admin) on every external interface. ADR-008 keeps external identity
providers (Keycloak, cloud IdPs) out of the prototype's scope.

Concepts:
- **Authentication**: proving who you are (username + password here).
- **Authorisation**: deciding what you may do (roles).
- **JWT**: a small signed document ("this is anna, role maintenance, valid until 18:00"). The
  gateway signs it with a secret; anyone changing it breaks the signature.
- **HttpOnly cookie**: the browser stores the token and sends it automatically, but page scripts
  can't read it, so an injected script can't steal it.
- **CSRF (cross-site request forgery)**: another website making your browser send a request to ours.
  Blocked by `SameSite=Strict` cookies plus a custom header that other sites can't add.
- **Argon2**: a deliberately slow password-hashing function, so stolen hashes are hard to crack.

## Options considered

| Label | Option | Pros | Cons |
|---|---|---|---|
| Best-quality | Keycloak (OIDC) with SSO, MFA and central user management | Industry standard; real identity lifecycle | Another heavy service; out of scope by ADR-008 |
| **Balanced (chosen)** | Gateway login: users in a generated file (Argon2 hashes), **JWT in an HttpOnly, SameSite=Strict cookie**, CSRF header on writes, three roles, login rate limit, service token for internal callers | Real authn/authz on every API; small; standard libraries (PyJWT 2.15, argon2-cffi 25.1, both MIT); easy to swap for OIDC later | No SSO, MFA or self-service; users managed by file |
| Simplest | One shared password (HTTP basic auth) | Minutes to build | No roles, no identities, so approvals can't be attributed |

## Decision

- **Roles** (each includes the one before):
  - `operator`: read everything and ask the assistant;
  - `maintenance`: also approve or reject proposals and upload images;
  - `admin`: everything.
- **Users**: `make env` creates three demo users (`operator`, `maintenance`, `admin`) with random
  passwords. The passwords go to `.env` (for the owner); only Argon2 hashes go to `secrets/users.json`.
  Both are gitignored.
- **Gateway**:
  - `POST /api/v1/auth/login` sets the session cookie (8 h); `POST /api/v1/auth/logout` clears it;
    `GET /api/v1/auth/me` says who is logged in.
  - A middleware requires a valid session for every `/api/v1/*` route except login.
  - Writes need the `X-IIoT-CSRF: 1` header.
  - Login is rate-limited per username and per client address.
- **Internal callers** (the MCP server) use a service token with the `operator` role (read-only).
- **Approvals**: the gateway passes the authenticated user to the agent, which records
  `decided_by: <username>` in the audit log. The agent is reachable only through the gateway.
- **Dashboard**: a sign-in page, the user and role in the top bar, sign out, and approve buttons
  only for maintenance and admin (the server enforces it regardless).

## When to revisit

- More than a handful of users, SSO or MFA required, or a security review asks for it: move to OIDC
  (Keycloak or the company IdP). The gateway's `current_user` becomes token validation against the
  IdP; roles map from IdP groups. About 2–3 days.

## Consequences

- Good: every API call is attributable; approvals name a person; least privilege by role.
- Bad: user management is a file; cookie `Secure` flag needs HTTPS (set via config when TLS is added).
