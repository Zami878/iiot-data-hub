"""The real model client: Claude via the official SDK (ADR-013)."""

from typing import Any

import anthropic

# If Claude declines a request on safety grounds, the API retries it on a fallback model chosen by
# refusal category, inside the same call ("default" routing; no model list to maintain).
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClaudeClient:
    def __init__(self, api_key: str) -> None:
        # The SDK already retries 429/5xx and connection errors with backoff (2 retries).
        self._client = anthropic.AsyncAnthropic(api_key=api_key, timeout=90.0, max_retries=2)

    async def create(self, **kwargs: Any) -> Any:
        return await self._client.beta.messages.create(
            betas=[FALLBACK_BETA], fallbacks="default", **kwargs
        )
