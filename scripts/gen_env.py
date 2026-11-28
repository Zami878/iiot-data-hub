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


def main() -> None:
    if ENV_FILE.exists():
        print(".env already exists, leaving it unchanged")
        values = dict(
            line.split("=", 1)
            for line in ENV_FILE.read_text().splitlines()
            if line and not line.startswith("#") and "=" in line
        )
    else:
        values = {
            "SIM_MQTT_PASSWORD": secrets.token_urlsafe(24),
            "DL_MQTT_PASSWORD": secrets.token_urlsafe(24),
            "INFLUX_TOKEN": "apiv3_" + secrets.token_urlsafe(48),
        }
        text = EXAMPLE.read_text()
        for key, value in values.items():
            text = text.replace(f"{key}=change-me", f"{key}={value}")
        ENV_FILE.write_text(text)
        ENV_FILE.chmod(0o600)
        print("wrote .env with fresh random secrets")

    SECRETS_DIR.mkdir(mode=0o700, exist_ok=True)
    SECRETS_DIR.chmod(0o700)  # only you can list or open the directory on the host
    INFLUX_TOKEN_FILE.write_text(json.dumps({"token": values["INFLUX_TOKEN"], "name": "admin"}))
    # The InfluxDB container runs as a different user (uid 1500) and must read this file,
    # so the file itself is world-readable; the 0700 directory protects it on the host.
    INFLUX_TOKEN_FILE.chmod(0o644)
    print(f"wrote {INFLUX_TOKEN_FILE.relative_to(ROOT)}")
    if shutil.which("docker") is None and not os.environ.get("CI"):
        print("note: docker not found on PATH")


if __name__ == "__main__":
    main()
