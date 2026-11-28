"""Configuration from environment variables (prefix AGENT_, plus the SDK's ANTHROPIC_API_KEY)."""

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AGENT_")

    model: str = "claude-opus-5-5"  # chosen by the project owner (ADR-013)
    effort: str = "medium"
    max_tokens: int = 4096
    max_tool_rounds: int = 6
    max_chats_per_minute: int = 10
    allowed_permissions: list[str] = Field(default_factory=lambda: ["read"])  # write tools: M4
    mcp_url: str = "http://localhost:8006/mcp"
    mcp_token: SecretStr
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    audit_path: Path | None = None  # JSON lines; None = log only
    http_port: int = 8005
    log_level: str = "INFO"
