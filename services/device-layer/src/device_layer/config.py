"""Configuration from environment variables (prefix DL_)."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DL_")

    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str = "device-layer"
    mqtt_password: SecretStr
    influx_url: str = "http://localhost:8181"
    influx_token: SecretStr
    influx_database: str = "iiot"
    registry_path: Path | None = None  # YAML device registry for Modbus/OPC UA devices
    buffer_max_readings: int = 50_000  # about an hour of 3 motors x 5 metrics at 1 Hz
    flush_interval_s: float = 1.0
    http_port: int = 8001
    log_level: str = "INFO"
