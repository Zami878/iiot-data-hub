"""Configuration comes only from environment variables (prefix SIM_), never from code."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SIM_")

    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str = "simulator"
    mqtt_password: SecretStr  # required: no default, so a missing secret fails at startup
    motors: int = 3
    interval_s: float = 1.0
    seed: int = 42
    log_level: str = "INFO"
