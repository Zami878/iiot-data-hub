"""Settings from environment variables: prefix AGENT_, plus ANTHROPIC_API_KEY or GEMINI_API_KEY."""

from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AGENT_")

    model: str = "claude-opus-5-5"  # chosen by the project owner (ADR-013)
    effort: str = "medium"
    max_tokens: int = 4096
    max_tool_rounds: int = 6
    max_chats_per_minute: int = 10
    max_chats_per_day: int = 200  # hard ceiling on the API bill; set lower on a public demo
    budget_path: Path | None = None  # where today's count is kept across restarts
    allowed_permissions: list[str] = Field(default_factory=lambda: ["read"])  # run directly
    proposal_permissions: list[str] = Field(default_factory=lambda: ["write"])  # need approval
    mcp_url: str = "http://localhost:8006/mcp"
    mcp_token: SecretStr
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    # Optional alternative (ADR-019): used only when no Anthropic key is set.
    gemini_api_key: SecretStr | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    gemini_model: str = "gemini-flash-lite-latest"  # most reliable on the free tier (ADR-019)
    audit_path: Path | None = None  # JSON lines; None = log only
    http_port: int = 8005
    log_level: str = "INFO"

    @field_validator("anthropic_api_key", "gemini_api_key", mode="before")
    @classmethod
    def _empty_key_means_none(cls, value: object) -> object:
        # Compose passes an empty string when .env has no key; that is "not configured".
        return None if isinstance(value, str) and not value.strip() else value
