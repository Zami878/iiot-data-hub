import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace as Obj
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.app import create_app
from agent.config import Settings
from agent.gemini import ModelUnavailableError
from agent.loop import ToolSpec
from agent.policy import (
    MAX_TOOL_RESULT_CHARS,
    DailyBudget,
    RateLimiter,
    allowed_tools,
    redact,
    untrusted,
)


def test_redaction_of_secrets_and_emails() -> None:
    text = (
        "key sk-ant-abc123def456ghi, token apiv3_ZZZZZZZZZZZZ, "
        "Bearer abcdefghijkl, mail jo@plant.example.com"
    )
    cleaned = redact(text)
    for secret in ("sk-ant-abc123", "apiv3_ZZZZ", "abcdefghijkl", "jo@plant"):
        assert secret not in cleaned


def test_untrusted_output_is_labelled_and_bounded() -> None:
    wrapped = untrusted("get_trend", "x" * (MAX_TOOL_RESULT_CHARS + 100))
    assert wrapped.startswith('<tool_output tool="get_trend">')
    assert wrapped.endswith("</tool_output>")
    assert "[truncated]" in wrapped


def test_permission_levels() -> None:
    perms = {"a": "read", "b": "write"}
    assert allowed_tools(perms, ["read"]) == {"a"}
    assert allowed_tools(perms, ["read", "write"]) == {"a", "b"}


def test_rate_limiter_uses_a_sliding_minute() -> None:
    now = [0.0]
    limiter = RateLimiter(2, clock=lambda: now[0])
    assert limiter.allow() and limiter.allow()
    assert not limiter.allow()
    now[0] = 61.0
    assert limiter.allow()


def test_daily_budget_resets_at_midnight_utc() -> None:
    day = ["2026-12-17"]
    budget = DailyBudget(2, today=lambda: day[0])
    assert budget.allow() and budget.allow()
    assert not budget.allow()
    assert budget.remaining() == 0
    day[0] = "2026-12-18"
    assert budget.allow()
    assert budget.remaining() == 1


def test_daily_budget_survives_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "budget.json"
    first = DailyBudget(2, path, today=lambda: "2026-12-17")
    assert first.allow() and first.allow()
    restarted = DailyBudget(2, path, today=lambda: "2026-12-17")
    assert not restarted.allow()


@pytest.mark.parametrize("content", ["not json", "null", "[]", '{"day": "2026-12-17"}'])
def test_unreadable_budget_file_starts_from_zero(tmp_path: Path, content: str) -> None:
    path = tmp_path / "budget.json"
    path.write_text(content)
    assert DailyBudget(1, path, today=lambda: "2026-12-17").allow()


def test_budget_keeps_working_when_its_file_cannot_be_written(tmp_path: Path) -> None:
    budget = DailyBudget(1, tmp_path / "missing-dir" / "budget.json", today=lambda: "2026-12-17")
    assert budget.allow()  # counted in memory; the write failure is only logged
    assert not budget.allow()


def test_a_released_slot_can_be_used_again(tmp_path: Path) -> None:
    path = tmp_path / "budget.json"
    budget = DailyBudget(1, path, today=lambda: "2026-12-17")
    assert budget.allow()
    budget.release()  # the model call failed: nothing was billed
    assert DailyBudget(1, path, today=lambda: "2026-12-17").allow()  # also after a restart


class OneAnswerLLM:
    async def create(self, **kwargs: Any) -> Obj:
        return Obj(
            content=[Obj(type="text", text="All good.")],
            stop_reason="end_turn",
            usage=Obj(input_tokens=10, output_tokens=5, cache_read_input_tokens=0),
            model="claude-opus-5-5",
        )


class NoTools:
    async def list_tools(self) -> list[ToolSpec]:
        return []

    async def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        raise AssertionError("not called")


def settings(tmp_path: Path, **over: Any) -> Settings:
    return Settings(mcp_token="t", audit_path=tmp_path / "audit.jsonl", **over)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(
        settings(tmp_path, max_chats_per_minute=2), llm=OneAnswerLLM(), tools=NoTools()
    )
    with TestClient(app) as c:
        yield c


def test_chat_answers_and_writes_a_redacted_audit_record(
    client: TestClient, tmp_path: Path
) -> None:
    response = client.post("/chat", json={"message": "status? my key is sk-ant-secret123456"})
    assert response.status_code == 200
    assert response.json()["answer"] == "All good."
    entry = json.loads((tmp_path / "audit.jsonl").read_text().splitlines()[-1])
    assert entry["outcome"] == "answered"
    assert "sk-ant-secret" not in entry["question"]
    assert entry["input_tokens"] == 10


def test_limits_are_enforced(client: TestClient) -> None:
    assert client.post("/chat", json={"message": "x" * 2001}).status_code == 422
    assert client.post("/chat", json={"message": "  "}).status_code == 422
    history = [{"role": "user", "text": "hi"}] * 11
    assert client.post("/chat", json={"message": "q", "history": history}).status_code == 422
    assert (
        client.post(
            "/chat", json={"message": "q", "history": [{"role": "system", "text": "x"}]}
        ).status_code
        == 422
    )


def test_rate_limit(client: TestClient) -> None:
    assert client.post("/chat", json={"message": "a"}).status_code == 200
    assert client.post("/chat", json={"message": "b"}).status_code == 200
    assert client.post("/chat", json={"message": "c"}).status_code == 429


def test_daily_cap(tmp_path: Path) -> None:
    app = create_app(settings(tmp_path, max_chats_per_day=1), llm=OneAnswerLLM(), tools=NoTools())
    with TestClient(app) as c:
        assert c.post("/chat", json={"message": "a"}).status_code == 200
        response = c.post("/chat", json={"message": "b"})
        assert response.status_code == 429
        assert "today" in response.json()["detail"]
        audit_lines = (tmp_path / "audit.jsonl").read_text().splitlines()
        assert json.loads(audit_lines[-1])["outcome"] == "daily_cap"


class FailingLLM:
    async def create(self, **kwargs: Any) -> Obj:
        raise ModelUnavailableError("bad key", 400)


def test_failed_model_calls_do_not_use_up_the_daily_cap(tmp_path: Path) -> None:
    app = create_app(settings(tmp_path, max_chats_per_day=1), llm=FailingLLM(), tools=NoTools())
    with TestClient(app) as c:
        assert c.post("/chat", json={"message": "a"}).status_code == 502
        assert c.post("/chat", json={"message": "b"}).status_code == 502  # not 429


class RateLimitedLLM:
    async def create(self, **kwargs: Any) -> Obj:
        raise ModelUnavailableError("You exceeded your current quota", 429)


def test_a_rate_limited_model_asks_the_user_to_wait(tmp_path: Path) -> None:
    app = create_app(settings(tmp_path), llm=RateLimitedLLM(), tools=NoTools())
    with TestClient(app) as c:
        response = c.post("/chat", json={"message": "a"})
        assert response.status_code == 429
        assert "wait a minute" in response.json()["detail"]


def test_without_api_key_the_assistant_says_it_is_not_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    app = create_app(settings(tmp_path), tools=NoTools())
    with TestClient(app) as c:
        response = c.post("/chat", json={"message": "hello"})
        assert response.status_code == 503
        assert "not configured" in response.json()["detail"]
        assert c.get("/readyz").json() == {"tools_reachable": True, "llm_configured": False}


def test_an_empty_api_key_counts_as_not_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Compose passes ANTHROPIC_API_KEY="" when .env has none; that must not look configured."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "  ")
    assert settings(tmp_path).anthropic_api_key is None
    app = create_app(settings(tmp_path), tools=NoTools())
    with TestClient(app) as c:
        assert c.post("/chat", json={"message": "hello"}).status_code == 503
        assert c.get("/readyz").json()["llm_configured"] is False
