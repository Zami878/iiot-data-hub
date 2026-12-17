"""Optional model client: Google Gemini via its REST API (ADR-019).

The chat loop (loop.py) speaks the Claude Messages format. This adapter translates that format to
Gemini's `generateContent` and translates the answer back, so the loop, the tools, the guardrails,
the approval flow and the audit log stay the same whichever model answers.

How the two formats map:
- Claude `system` blocks        -> Gemini `systemInstruction`
- Claude `tools` (JSON Schema)  -> Gemini `functionDeclarations` (`parametersJsonSchema`)
- assistant `tool_use` block    <- Gemini `functionCall` part
- user `tool_result` block      -> Gemini `functionResponse` part (matched by tool name)
Gemini's own reply parts are kept on each block (`raw`) and sent back unchanged on the next turn:
newer models attach a "thought signature" to function calls and reject a history without it.
"""

import asyncio
import itertools
from types import SimpleNamespace
from typing import Any

import httpx

API = "https://generativelanguage.googleapis.com/v1beta"
RETRY_STATUS = {429, 500, 503}  # rate limited or overloaded: worth one or two more tries
RETRIES = 2
# The free tier has a low per-minute limit and its 429 says how long to wait (RetryInfo). We wait
# that long, but never more than this: a person is waiting for the answer.
MAX_RETRY_WAIT_S = 30.0


def error_message(response: httpx.Response) -> str:
    """Gemini's own error message, short enough for a log line (the body never holds the key)."""
    try:
        return str(response.json()["error"]["message"])[:300]
    except ValueError, KeyError, TypeError:
        return response.text[:300]


def retry_after(response: httpx.Response, fallback_s: float) -> float:
    """Seconds to wait before retrying: Gemini's RetryInfo if given (capped), else the fallback."""
    try:
        for detail in response.json()["error"].get("details", []):
            if detail.get("@type", "").endswith("RetryInfo"):
                seconds = float(str(detail["retryDelay"]).rstrip("s"))
                return min(seconds, MAX_RETRY_WAIT_S)
    except ValueError, KeyError, TypeError, AttributeError:
        pass
    return fallback_s


_ids = itertools.count(1)


class ModelUnavailableError(Exception):
    """The model API answered with an error or could not be reached (mapped to HTTP 502)."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def _block(**fields: Any) -> SimpleNamespace:
    return SimpleNamespace(**fields)


def to_gemini_contents(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Claude-format message list -> Gemini `contents`."""
    names_by_id: dict[str, str] = {}  # tool_use id -> tool name, for the matching functionResponse
    contents: list[dict[str, Any]] = []
    for message in messages:
        content = message["content"]
        if message["role"] == "assistant":
            if isinstance(content, str):
                parts: list[dict[str, Any]] = [{"text": content}]
            else:  # blocks from an earlier from_gemini_response(): replay Gemini's own parts
                parts = []
                for block in content:
                    if block.type == "tool_use":
                        names_by_id[block.id] = block.name
                    parts.append(block.raw)
            contents.append({"role": "model", "parts": parts})
        elif isinstance(content, str):
            contents.append({"role": "user", "parts": [{"text": content}]})
        else:  # a list of tool_result blocks
            parts = [
                {
                    "functionResponse": {
                        "name": names_by_id.get(r["tool_use_id"], "unknown"),
                        "response": {"error" if r.get("is_error") else "output": r["content"]},
                    }
                }
                for r in content
            ]
            contents.append({"role": "user", "parts": parts})
    return contents


def from_gemini_response(body: dict[str, Any], model: str) -> SimpleNamespace:
    """Gemini `generateContent` answer -> an object shaped like a Claude Messages response."""
    candidates = body.get("candidates") or []
    if not candidates:  # the prompt itself was blocked
        return _block(content=[], stop_reason="refusal", usage=None, model=model)
    candidate = candidates[0]
    blocks: list[SimpleNamespace] = []
    for part in (candidate.get("content") or {}).get("parts", []):
        if "functionCall" in part:
            call = part["functionCall"]
            blocks.append(
                _block(
                    type="tool_use",
                    id=f"call_{next(_ids)}",
                    name=call["name"],
                    input=call.get("args") or {},
                    raw=part,
                )
            )
        elif part.get("thought"):
            blocks.append(_block(type="thinking", raw=part))
        elif "text" in part:
            blocks.append(_block(type="text", text=part["text"], raw=part))
        else:
            blocks.append(_block(type="other", raw=part))
    finish = candidate.get("finishReason", "STOP")
    if any(b.type == "tool_use" for b in blocks):
        stop = "tool_use"
    elif finish == "MAX_TOKENS":
        stop = "max_tokens"
    elif finish in {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"}:
        stop = "refusal"
    else:
        stop = "end_turn"
    meta = body.get("usageMetadata") or {}
    usage = _block(
        input_tokens=meta.get("promptTokenCount", 0),
        output_tokens=meta.get("candidatesTokenCount", 0) + meta.get("thoughtsTokenCount", 0),
        cache_read_input_tokens=meta.get("cachedContentTokenCount", 0),
    )
    return _block(
        content=blocks, stop_reason=stop, usage=usage, model=body.get("modelVersion", model)
    )


class GeminiClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        http: httpx.AsyncClient | None = None,
        retry_delay_s: float = 2.0,
    ) -> None:
        self._model, self._retry_delay_s = model, retry_delay_s
        # The key goes in a header, never in the URL, so it can't end up in access logs.
        self._http = http or httpx.AsyncClient(
            base_url=API, timeout=90.0, headers={"x-goog-api-key": api_key}
        )

    async def create(self, **kwargs: Any) -> SimpleNamespace:
        """Same keyword arguments as Claude's messages.create; Claude-only ones are ignored."""
        system: list[dict[str, Any]] = kwargs["system"]
        tools: list[dict[str, Any]] = kwargs.get("tools") or []
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": b["text"]} for b in system]},
            "contents": to_gemini_contents(kwargs["messages"]),
            "generationConfig": {"maxOutputTokens": kwargs["max_tokens"]},
        }
        if tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t["name"],
                            "description": t["description"],
                            "parametersJsonSchema": t["input_schema"],
                        }
                        for t in tools
                    ]
                }
            ]
        for attempt in range(RETRIES + 1):
            try:
                response = await self._http.post(
                    f"/models/{self._model}:generateContent", json=body
                )
            except httpx.HTTPError as exc:
                raise ModelUnavailableError(f"Gemini unreachable: {exc!r}") from exc
            if response.status_code not in RETRY_STATUS or attempt == RETRIES:
                break
            fallback = self._retry_delay_s * 2**attempt  # 2 s, then 4 s
            await asyncio.sleep(retry_after(response, fallback) if self._retry_delay_s else 0)
        if response.status_code >= 400:
            raise ModelUnavailableError(error_message(response), response.status_code)
        return from_gemini_response(response.json(), self._model)
