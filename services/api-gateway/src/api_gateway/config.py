"""Configuration from environment variables (prefix API_)."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="API_")

    influx_url: str = "http://localhost:8181"
    influx_token: SecretStr
    influx_database: str = "iiot"
    stale_after_s: float = 10.0  # a value older than this is shown as stale
    http_port: int = 8000
    log_level: str = "INFO"
