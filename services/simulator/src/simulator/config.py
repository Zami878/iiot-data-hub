"""Configuration comes only from environment variables (prefix SIM_), never from code."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SIM_")

    devices: str = "motor-1:mqtt,motor-2:modbus,motor-3:opcua"
    interval_s: float = 1.0
    seed: int = 42

    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str = "simulator"
    mqtt_password: SecretStr  # required: no default, so a missing secret fails at startup

    listen_host: str = "0.0.0.0"  # noqa: S104 - inside a container; Compose controls exposure
    modbus_port: int = 5020
    opcua_port: int = 4840
    http_port: int = 8002
    control_token: SecretStr  # bearer token for the fault-injection API

    log_level: str = "INFO"
