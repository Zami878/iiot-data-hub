"""Configuration from environment variables (prefix MCP_)."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MCP_")

    api_url: str = "http://localhost:8000"  # the API gateway
    api_token: SecretStr | None = None  # the gateway's service token (ADR-016)
    ml_url: str = "http://localhost:8004"  # the ML service (model card)
    token: SecretStr  # clients must send "Authorization: Bearer <token>"
    cmms_url: str = "http://localhost:8007"  # write tools go to the CMMS
    cmms_token: SecretStr
    http_port: int = 8006
    log_level: str = "INFO"
