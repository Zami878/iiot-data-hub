"""The Gemini adapter, against a fake Gemini server: no network, no key needed."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from agent import gemini
from agent.app import create_app
from agent.claude import ClaudeClient
from agent.config import Settings
from agent.gemini import GeminiClient, ModelUnavailableError
from agent.loop import LoopConfig, ToolSpec, run_chat

CONFIG = LoopConfig("ignored-for-gemini", "medium", 1024, 3)


class Tools:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def list_tools(self) -> list[ToolSpec]:
        schema = {"type": "object", "properties": {"motor_id": {"type": "string"}}}
        return [ToolSpec("get_motor_status", "Status of one motor", schema)]

    async def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        self.calls.append((name, arguments))
        return '{"health_score": 41}', False


def fake_gemini(*answers: tuple[int, dict[str, Any]]) -> tuple[GeminiClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []
    queue = list(answers)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        status_code, body = queue.pop(0)
        return httpx.Response(status_code, json=body)

    http = httpx.AsyncClient(
        base_url=gemini.API,
        transport=httpx.MockTransport(handler),
        headers={"x-goog-api-key": "test-key"},
    )
    return GeminiClient("test-key", "gemini-test", http=http, retry_delay_s=0), seen


CALL: dict[str, Any] = {
    "candidates": [
        {
            "content": {
                "role": "model",
                "parts": [
                    {
                        "functionCall": {
                            "name": "get_motor_status",
                            "args": {"motor_id": "motor-2"},
                        },
                        "thoughtSignature": "sig-abc",
                    }
                ],
            },
            "finishReason": "STOP",
        }
    ],
    "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 10},
    "modelVersion": "gemini-test-001",
}
ANSWER: dict[str, Any] = {
    "candidates": [
        {
            "content": {"role": "model", "parts": [{"text": "Motor 2 is at health 41."}]},
            "finishReason": "STOP",
        }
    ],
    "usageMetadata": {"promptTokenCount": 150, "candidatesTokenCount": 8},
    "modelVersion": "gemini-test-001",
}


async def test_a_full_tool_round_trip_through_the_real_loop() -> None:
    client, seen = fake_gemini((200, CALL), (200, ANSWER))
    tools = Tools()
    result = await run_chat(client, tools, {"get_motor_status"}, CONFIG, [], "How is motor 2?")

    assert result.answer == "Motor 2 is at health 41."
    assert tools.calls == [("get_motor_status", {"motor_id": "motor-2"})]
    assert result.model == "gemini-test-001"
    assert (result.input_tokens, result.output_tokens) == (250, 18)

    first = json.loads(seen[0].content)
    declaration = first["tools"][0]["functionDeclarations"][0]
    assert declaration["name"] == "get_motor_status"
    assert declaration["parametersJsonSchema"]["properties"]["motor_id"] == {"type": "string"}
    assert "plant" in first["systemInstruction"]["parts"][0]["text"].lower()

    second = json.loads(seen[1].content)["contents"]
    # Gemini's own part comes back unchanged, thought signature included
    assert second[1] == {"role": "model", "parts": [CALL["candidates"][0]["content"]["parts"][0]]}
    response = second[2]["parts"][0]["functionResponse"]
    assert response["name"] == "get_motor_status"
    assert "<tool_output" in response["response"]["output"]  # still labelled as untrusted data


async def test_the_key_travels_in_a_header_never_in_the_url() -> None:
    client, seen = fake_gemini((200, ANSWER))
    await run_chat(client, Tools(), set(), CONFIG, [], "hi")
    assert seen[0].headers["x-goog-api-key"] == "test-key"
    assert "test-key" not in str(seen[0].url)
    assert seen[0].url.path.endswith("/models/gemini-test:generateContent")


async def test_rate_limit_is_retried() -> None:
    client, seen = fake_gemini((429, {"error": {"message": "slow down"}}), (200, ANSWER))
    result = await run_chat(client, Tools(), set(), CONFIG, [], "hi")
    assert result.answer == "Motor 2 is at health 41."
    assert len(seen) == 2


async def test_errors_become_model_unavailable() -> None:
    client, _ = fake_gemini((400, {"error": {"message": "API key not valid"}}))
    with pytest.raises(ModelUnavailableError) as caught:
        await run_chat(client, Tools(), set(), CONFIG, [], "hi")
    assert caught.value.status_code == 400


async def test_a_blocked_prompt_is_a_refusal() -> None:
    client, _ = fake_gemini((200, {"promptFeedback": {"blockReason": "SAFETY"}}))
    result = await run_chat(client, Tools(), set(), CONFIG, [], "something unsafe")
    assert result.answer == "I can't help with that request."


def test_claude_is_preferred_and_gemini_is_the_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def provider(**env: str) -> str:
        for key in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
            monkeypatch.delenv(key, raising=False)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        app = create_app(Settings(mcp_token="t", audit_path=tmp_path / "a.jsonl"), tools=Tools())
        assert isinstance(app.state.llm, ClaudeClient | GeminiClient)
        return type(app.state.llm).__name__

    assert provider(GEMINI_API_KEY="g") == "GeminiClient"
    assert provider(ANTHROPIC_API_KEY="sk-ant-x", GEMINI_API_KEY="g") == "ClaudeClient"


def test_retry_waits_as_long_as_gemini_asks_within_a_cap() -> None:
    def rate_limited(delay: str) -> httpx.Response:
        return httpx.Response(
            429,
            json={
                "error": {
                    "message": "You exceeded your current quota",
                    "details": [
                        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}
                    ],
                }
            },
        )

    assert gemini.retry_after(rate_limited("17s"), fallback_s=2.0) == 17.0
    assert gemini.retry_after(rate_limited("120s"), fallback_s=2.0) == gemini.MAX_RETRY_WAIT_S
    assert gemini.retry_after(httpx.Response(503, text="overloaded"), fallback_s=2.0) == 2.0


def test_error_message_is_readable_and_short() -> None:
    response = httpx.Response(
        429,
        json={
            "error": {"code": 429, "message": "You exceeded your current quota", "x": "y" * 5000}
        },
    )
    assert gemini.error_message(response) == "You exceeded your current quota"
    assert len(gemini.error_message(httpx.Response(500, text="z" * 5000))) <= 300
