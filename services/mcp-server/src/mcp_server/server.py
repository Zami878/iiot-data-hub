"""The MCP server: registers the plant tools and guards them with a bearer token."""

import secrets
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from mcp_server.tools import MetricName, PlantTools

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

READ_ONLY = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)


def build_server(tools: PlantTools) -> MCPServer:
    server = MCPServer(
        name="iiot-plant",
        title="IIoT Data Hub plant tools",
        instructions="Read-only tools for the motors on Plant 1 / Line A. All data is simulated.",
    )

    @server.tool(annotations=READ_ONLY)
    async def list_motors() -> dict[str, Any]:
        """List every motor on the line with its status, health score (0-100, 100 = healthy),
        predicted fault and estimated time to failure in hours."""
        return await tools.list_motors()

    @server.tool(annotations=READ_ONLY)
    async def get_motor_status(motor_id: str) -> dict[str, Any]:
        """Current readings (temperature, vibration, current, speed, load) and the latest ML
        prediction for one motor, including the factors that drove the prediction.
        motor_id looks like 'motor-2'."""
        return await tools.get_motor_status(motor_id)

    @server.tool(annotations=READ_ONLY)
    async def get_trend(motor_id: str, metric: MetricName, minutes: int = 60) -> dict[str, Any]:
        """Summary of one metric over the last `minutes` (1-1440): first, last, min, max, mean,
        change, and about 12 sampled values oldest first. Vibration is RMS in mm/s; ISO 10816 zones:
        good < 2.8, acceptable < 4.5, unsatisfactory < 7.1, damage >= 7.1."""
        return await tools.get_trend(motor_id, metric, minutes)

    @server.tool(annotations=READ_ONLY)
    async def get_model_info() -> dict[str, Any]:
        """Which ML model version makes the predictions, its test metrics and known limitations."""
        return await tools.get_model_info()

    return server


def require_bearer(app: ASGIApp, token: str) -> ASGIApp:
    """Reject every HTTP request without the right token (constant-time comparison)."""
    expected = f"Bearer {token}".encode()

    async def guarded(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            if scope.get("path") == "/healthz":
                await send(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [(b"content-type", b"text/plain")],
                    }
                )
                await send({"type": "http.response.body", "body": b"ok"})
                return
            given = dict(scope.get("headers", [])).get(b"authorization", b"")
            if not secrets.compare_digest(given, expected):
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [(b"content-type", b"text/plain")],
                    }
                )
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
        await app(scope, receive, send)

    return guarded


def create_app(api_url: str, ml_url: str, token: str) -> ASGIApp:
    tools = PlantTools(
        httpx.AsyncClient(base_url=api_url, timeout=10),
        httpx.AsyncClient(base_url=ml_url, timeout=10),
    )
    inner = build_server(tools).streamable_http_app(
        stateless_http=True,
        json_response=True,
        host="0.0.0.0",  # noqa: S104 - inside the container
    )
    return require_bearer(inner, token)
