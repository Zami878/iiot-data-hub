"""Configuration from environment variables (prefix VISION_)."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VISION_", protected_namespaces=())

    model_dir: Path = Path("ml/models/vision-v1")
    interval_s: float = 3.0  # one part passes the camera every few seconds
    defect_rate: float = 0.1
    seed: int = 21
    station_id: str = "line-a-camera"
    influx_url: str = "http://localhost:8181"
    influx_token: SecretStr
    influx_database: str = "iiot"
    http_port: int = 8008
    log_level: str = "INFO"
