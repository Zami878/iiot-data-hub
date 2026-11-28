"""Configuration from environment variables (prefix FS_)."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FS_")

    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str = "feature-service"
    mqtt_password: SecretStr
    influx_url: str = "http://localhost:8181"
    influx_token: SecretStr
    influx_database: str = "iiot"
    window_s: float = 60.0
    hop_s: float = 10.0
    min_samples: int = 30  # per metric; fewer means the window is too sparse to trust
    http_port: int = 8003
    log_level: str = "INFO"
