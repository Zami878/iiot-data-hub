"""Configuration from environment variables (prefix CMMS_)."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CMMS_")

    db_path: Path = Path("cmms.db")
    parts_path: Path = Path("deploy/compose/cmms/parts.yaml")
    rules_path: Path = Path("deploy/compose/cmms/prescriptions.yaml")
    token: SecretStr  # callers send "Authorization: Bearer <token>"
    http_port: int = 8007
    log_level: str = "INFO"
