"""Create .env and secrets/ with fresh random credentials, if they don't exist yet.

Nothing secret is ever committed: .env and secrets/ are in .gitignore, and every
clone generates its own values. Run via `make env` (make up does it automatically).
"""

import json
import os
import secrets
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
EXAMPLE = ROOT / ".env.example"
SECRETS_DIR = ROOT / "secrets"
INFLUX_TOKEN_FILE = SECRETS_DIR / "influx-admin-token.json"


def _parse(text: str) -> dict[str, str]:
    pairs = (
        line.split("=", 1) for line in text.splitlines() if "=" in line and not line.startswith("#")
    )
    return {key.strip(): value.strip() for key, value in pairs}


def _fresh_secret(key: str) -> str:
    return (
        ("apiv3_" + secrets.token_urlsafe(48))
        if key == "INFLUX_TOKEN"
        else secrets.token_urlsafe(24)
    )


# Internal secrets that are always generated, whether or not .env.example lists them yet.
GENERATED_SECRETS = (
    "AGENT_MCP_TOKEN",
    "CMMS_TOKEN",
    "AUTH_JWT_SECRET",  # signs dashboard sessions (ADR-016)
    "API_SERVICE_TOKEN",  # lets the MCP server read the API
    "OPERATOR_PASSWORD",  # demo users: passwords stay in .env, only hashes go to secrets/
    "MAINTENANCE_PASSWORD",
    "ADMIN_PASSWORD",
)
USERS_FILE = SECRETS_DIR / "users.json"
DEMO_USERS = (("operator", "operator"), ("maintenance", "maintenance"), ("admin", "admin"))


def main() -> None:
    example = _parse(EXAMPLE.read_text()) | dict.fromkeys(GENERATED_SECRETS, "change-me")
    if not ENV_FILE.exists():
        text = EXAMPLE.read_text()
        for key, value in example.items():
            if value == "change-me":
                text = text.replace(f"{key}=change-me", f"{key}={_fresh_secret(key)}")
        ENV_FILE.write_text(text)
        ENV_FILE.chmod(0o600)
        print("wrote .env with fresh random secrets")
    # Then, for a new or an existing .env: keep every value, add settings it doesn't have yet.
    current = _parse(ENV_FILE.read_text())
    missing = [key for key in example if key not in current]
    if missing:
        lines = [
            f"{k}={_fresh_secret(k) if example[k] == 'change-me' else example[k]}" for k in missing
        ]
        with ENV_FILE.open("a") as f:
            f.write("\n# Added by make env\n" + "\n".join(lines) + "\n")
        print(f"added to .env: {', '.join(missing)}")
    else:
        print(".env is up to date, leaving it unchanged")
    values = _parse(ENV_FILE.read_text())

    SECRETS_DIR.mkdir(mode=0o700, exist_ok=True)
    SECRETS_DIR.chmod(0o700)  # only you can list or open the directory on the host
    INFLUX_TOKEN_FILE.write_text(json.dumps({"token": values["INFLUX_TOKEN"], "name": "admin"}))
    # The InfluxDB container runs as a different user (uid 1500) and must read this file,
    # so the file itself is world-readable; the 0700 directory protects it on the host.
    INFLUX_TOKEN_FILE.chmod(0o644)
    print(f"wrote {INFLUX_TOKEN_FILE.relative_to(ROOT)}")

    # Demo users for the dashboard (ADR-016): Argon2 hashes only, never the passwords.
    from argon2 import PasswordHasher

    hasher = PasswordHasher()
    users = [
        {
            "username": name,
            "role": role,
            "password_hash": hasher.hash(values[f"{name.upper()}_PASSWORD"]),
        }
        for name, role in DEMO_USERS
    ]
    USERS_FILE.write_text(json.dumps({"users": users}, indent=2))
    USERS_FILE.chmod(0o644)  # read by the gateway container (another uid); the directory is 0700
    print(
        f"wrote {USERS_FILE.relative_to(ROOT)} "
        "(users: operator, maintenance, admin; their passwords are in .env)"
    )
    if shutil.which("docker") is None and not os.environ.get("CI"):
        print("note: docker not found on PATH")


if __name__ == "__main__":
    main()
