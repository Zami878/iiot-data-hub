"""Tool executor backed by our MCP server (streamable HTTP, bearer token)."""

import json
from typing import Any

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from agent.loop import ToolSpec


class McpTools:
    """Opens one MCP session per chat (the server is stateless, so this stays simple)."""

    def __init__(self, url: str, token: str) -> None:
        self._url = url
        self._headers = {"Authorization": f"Bearer {token}"}

    async def _session_call(self, fn: Any) -> Any:
        async with httpx2.AsyncClient(headers=self._headers, timeout=15) as http:
            async with streamable_http_client(self._url, http_client=http) as streams:
                async with ClientSession(streams[0], streams[1]) as session:
                    await session.initialize()
                    return await fn(session)

    async def list_tools(self) -> list[ToolSpec]:
        async def run(session: ClientSession) -> list[ToolSpec]:
            listed = await session.list_tools()
            return [
                ToolSpec(t.name, t.description or "", dict(t.input_schema)) for t in listed.tools
            ]

        result: list[ToolSpec] = await self._session_call(run)
        return result

    async def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        async def run(session: ClientSession) -> tuple[str, bool]:
            result = await session.call_tool(name, arguments)
            if result.structured_content is not None:
                text = json.dumps(result.structured_content, default=str)
            else:
                text = "\n".join(c.text for c in result.content if c.type == "text")
            return text, bool(result.is_error)

        try:
            outcome: tuple[str, bool] = await self._session_call(run)
            return outcome
        except Exception as exc:
            return f"The tool could not be reached ({type(exc).__name__}).", True

    async def reachable(self) -> bool:
        try:
            await self.list_tools()
        except Exception:
            return False
        return True
