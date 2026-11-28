"""Run the real MCP server over HTTP and talk to it with the real MCP client."""

import asyncio
import socket
from collections.abc import AsyncIterator

import httpx
import httpx2
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from mcp_server.server import build_server, require_bearer
from mcp_server.tools import PERMISSIONS, PlantTools


@pytest.fixture
async def server_url(tools: PlantTools) -> AsyncIterator[str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = require_bearer(
        build_server(tools).streamable_http_app(stateless_http=True, json_response=True), "s3cret"
    )
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    await task


async def test_tool_annotations_match_the_permission_table(server_url: str) -> None:
    async with httpx2.AsyncClient(headers={"Authorization": "Bearer s3cret"}) as http:
        async with streamable_http_client(f"{server_url}/mcp", http_client=http) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                listed = (await session.list_tools()).tools
                assert {t.name for t in listed} == set(PERMISSIONS)
                for t in listed:  # the MCP annotation must agree with our permission table
                    assert t.annotations is not None
                    assert t.annotations.read_only_hint == (PERMISSIONS[t.name] == "read"), t.name
                result = await session.call_tool("get_motor_status", {"motor_id": "motor-2"})
                assert not result.is_error
                bad = await session.call_tool("get_motor_status", {"motor_id": "../etc"})
                assert bad.is_error


async def test_requests_without_the_token_are_refused(server_url: str) -> None:
    async with httpx.AsyncClient() as http:
        assert (await http.post(f"{server_url}/mcp", json={})).status_code == 401
        wrong = await http.post(
            f"{server_url}/mcp", json={}, headers={"Authorization": "Bearer nope"}
        )
        assert wrong.status_code == 401
        assert (await http.get(f"{server_url}/healthz")).status_code == 200
