"""Configuration from environment variables (prefix API_)."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="API_")

    registry_path: Path | None = None  # the plant's device list; None = list whatever reports
    agent_url: str = "http://localhost:8005"  # the assistant (ADR-013)
    cmms_url: str = "http://localhost:8007"  # the mock CMMS (ADR-014)
    vision_url: str = "http://localhost:8008"  # the vision quality check (ADR-015)
    device_layer_url: str = "http://localhost:8001"  # edge ingest stats (Edge page)
    feature_url: str = "http://localhost:8003"  # feature service stats (Edge page)
    # Login and roles (ADR-016). Secure by default: startup fails without the secrets.
    auth_required: bool = True
    users_path: Path | None = None
    jwt_secret: SecretStr | None = None
    service_token: SecretStr | None = None  # for internal callers such as the MCP server
    session_hours: float = 8
    cookie_secure: bool = False  # set true once the dashboard is served over HTTPS
    cmms_token: SecretStr | None = None
    influx_url: str = "http://localhost:8181"
    influx_token: SecretStr
    influx_database: str = "iiot"
    stale_after_s: float = 10.0  # a value older than this is shown as stale
    http_port: int = 8000
    log_level: str = "INFO"
