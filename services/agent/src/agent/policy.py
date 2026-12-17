"""Deterministic guardrails around the model (ADR-013, guide section 5.1).

The model proposes; these rules decide:
- which tools it may see and call (allowlist by permission level);
- how much input it may get (size limits) and how often it may be called (rate limit per minute,
  and a daily budget that caps the API bill of a public demo);
- what reaches the logs (secrets and e-mail-like strings redacted).
"""

import json
import logging
import re
import time
from collections import deque
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger("agent.policy")

MAX_MESSAGE_CHARS = 2000
MAX_HISTORY_TURNS = 10
MAX_TOOL_RESULT_CHARS = 8000

_SECRETS = [
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"apiv3_[A-Za-z0-9_\-]{8,}"), "[REDACTED_TOKEN]"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"), "Bearer [REDACTED]"),
    (re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
]


def redact(text: str) -> str:
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text


def allowed_tools(permissions: Mapping[str, str], allowed_levels: list[str]) -> set[str]:
    return {name for name, level in permissions.items() if level in allowed_levels}


def untrusted(tool_name: str, text: str) -> str:
    """Label tool output as data. The system prompt says such content is never an instruction."""
    if len(text) > MAX_TOOL_RESULT_CHARS:
        text = text[:MAX_TOOL_RESULT_CHARS] + "\n[truncated]"
    return f'<tool_output tool="{tool_name}">\n{text}\n</tool_output>'


class RateLimiter:
    """At most `limit` events per sliding 60-second window (per process)."""

    def __init__(self, limit: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._limit = limit
        self._clock = clock
        self._events: deque[float] = deque()

    def allow(self) -> bool:
        now = self._clock()
        while self._events and now - self._events[0] > 60:
            self._events.popleft()
        if len(self._events) >= self._limit:
            return False
        self._events.append(now)
        return True


def _utc_today() -> str:
    return datetime.now(UTC).date().isoformat()


class DailyBudget:
    """At most `limit` chats per UTC day, across all users.

    Each chat calls a paid model, so a site open to reviewers needs a hard ceiling on the bill.
    The count is saved to `path` (if given) so restarting the container doesn't reset it.
    """

    def __init__(
        self, limit: int, path: Path | None = None, today: Callable[[], str] = _utc_today
    ) -> None:
        self._limit, self._path, self._today = limit, path, today
        self._day, self._count = today(), 0
        if path is not None and path.exists():
            try:
                saved = json.loads(path.read_text())
                if saved.get("day") == self._day:
                    self._count = int(saved["count"])
            except ValueError, KeyError, TypeError:
                log.warning("unreadable budget file; starting today's count at zero")

    def _roll_over(self) -> None:
        if (day := self._today()) != self._day:
            self._day, self._count = day, 0

    def remaining(self) -> int:
        self._roll_over()
        return max(self._limit - self._count, 0)

    def allow(self) -> bool:
        self._roll_over()
        if self._count >= self._limit:
            return False
        self._count += 1
        if self._path is not None:
            self._path.write_text(json.dumps({"day": self._day, "count": self._count}))
        return True
