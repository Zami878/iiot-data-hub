"""Configuration from environment variables (prefix ML_)."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ML_", protected_namespaces=())

    model_dir: Path = Path("ml/models/v1")
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str = "ml-service"
    mqtt_password: SecretStr
    influx_url: str = "http://localhost:8181"
    influx_token: SecretStr
    influx_database: str = "iiot"
    http_port: int = 8004
    log_level: str = "INFO"
