# Deploying to a cloud VM (HTTPS)

The live demo runs on one small VM (Azure B2s: 2 vCPU, 4 GB RAM, Ubuntu 24.04) with the same
Compose stack as local development, plus **Caddy** as the only public service. Caddy gets and
renews a Let's Encrypt certificate on its own. Without a domain, [sslip.io](https://sslip.io)
gives every IP address a name: `172-198-164-178.sslip.io` resolves to `172.198.164.178`.

## What changes in the cloud (`deploy/cloud/compose.cloud.yaml`)

| Setting | Local | Cloud |
|---|---|---|
| Public ports | none (all bound to 127.0.0.1) | 80 and 443, Caddy only; HTTP redirects to HTTPS |
| Session cookie | `HttpOnly; SameSite=Strict` | adds `Secure` (HTTPS only) |
| Assistant daily cap | 200 questions | 50 (`AGENT_MAX_CHATS_PER_DAY`) |
| HSTS | no | `max-age=31536000` |

## Steps

1. **VM:** Ubuntu 24.04, 4 GB RAM or more, 30 GB or more of disk. In the network security group, allow
   inbound 22 (SSH, ideally only from your IP), 80 and 443. Set a budget alert.
2. **Docker:** install Docker Engine and the Compose plugin from Docker's apt repository, and add
   your user to the `docker` group. With 4 GB RAM, add a 4 GB swap file: the first build is
   memory hungry.
3. **Code:** clone the repo (or copy a `git archive`) to `~/iiot-data-hub`.
4. **Secrets:** `make env` creates `.env` and `secrets/` with new random passwords. Never copy
   your laptop's `.env`. Then add your site name:
   `echo "SITE_ADDRESS=<ip-with-dashes>.sslip.io" >> .env`
5. **Start:** `make up CLOUD=1`. The first build takes about 15 minutes on a B2s.
6. **Check:** `https://<ip-with-dashes>.sslip.io` shows the sign-in page with a valid certificate,
   and `curl https://…/api/v1/overview` answers 401.
7. **Assistant (optional):** append `GEMINI_API_KEY=…` (or `ANTHROPIC_API_KEY=…`) to `.env` on the
   VM, then run `make up CLOUD=1` again.

Sign-in passwords for the demo users are in the VM's `.env` (`OPERATOR_PASSWORD`,
`MAINTENANCE_PASSWORD`, `ADMIN_PASSWORD`). Share them only with reviewers.

## Updating

Copy the new code, then run `make up CLOUD=1`. Compose rebuilds and restarts only what changed, and data
volumes (InfluxDB, CMMS, certificates) are kept.

## Known issue

If `make env` fails with PyPI timeouts on the VM (this happened on Azure, where `curl` worked but `uv` and
`pip` timed out), install `argon2-cffi` from wheels downloaded elsewhere and run
`python scripts/gen_env.py` directly. Start with `make -o env up CLOUD=1` so the `env` step is skipped.
