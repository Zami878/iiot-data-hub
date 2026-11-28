"""North-facing API: readings, predictions and history for the dashboard (and later the agent).

The storage object is created in the app's lifespan and handed to endpoints through a
FastAPI *dependency* (`get_store`). Tests replace that dependency with a fake, so endpoint
logic is tested without a database.
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, Protocol

import httpx
from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse

from api_gateway.config import Settings
from api_gateway.models import (
    History,
    HistoryPoint,
    LatestReadings,
    LatestValue,
    MotorList,
    MotorSummary,
    Overview,
    PredictionView,
)
from iiot_common.messages import Factor
from iiot_common.reading import ID_PATTERN, Metric, Quality
from iiot_common.registry import load_registry
from iiot_common.storage import InfluxStore, StorageError

log = logging.getLogger("api_gateway")

# Browser security headers. The CSP only allows scripts and styles from our own origin,
# which blocks injected inline scripts (cross-site scripting).
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}

Row = dict[str, Any]


class ReadingQueries(Protocol):
    async def ping(self) -> bool: ...
    async def latest_readings(self, device_id: str, lookback_s: int = 300) -> Sequence[Row]: ...
    async def device_ids(self, lookback_s: int = 3600) -> list[str]: ...
    async def latest_prediction(self, device_id: str, lookback_s: int = 600) -> Row | None: ...
    async def history(self, device_id: str, metric: str, minutes: int, bin_s: int) -> list[Row]: ...


def parse_influx_time(value: str) -> datetime:
    """InfluxDB returns UTC timestamps without a timezone suffix; make them explicit."""
    ts = datetime.fromisoformat(value)
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def to_values(rows: Sequence[Row], stale_after_s: float) -> list[LatestValue]:
    """Database rows -> API values, marking anything older than `stale_after_s` as stale."""
    now = datetime.now(UTC)
    values = []
    for row in rows:
        ts = parse_influx_time(row["time"])
        age_s = (now - ts).total_seconds()
        quality = Quality(row["quality"])
        if age_s > stale_after_s and quality is Quality.GOOD:
            quality = Quality.STALE
        values.append(
            LatestValue(
                metric=row["metric"],
                value=row["value"],
                unit=row["unit"],
                quality=quality,
                source_protocol=row["source_protocol"],
                ts=ts,
                age_s=round(age_s, 2),
            )
        )
    return values


def to_prediction(row: Row) -> PredictionView:
    ts = parse_influx_time(row["time"])
    factors = [Factor.model_validate(f) for f in json.loads(row.get("top_factors") or "[]")]
    return PredictionView(
        device_id=row["device_id"],
        ts=ts,
        age_s=round((datetime.now(UTC) - ts).total_seconds(), 2),
        model_version=row["model_version"],
        anomaly_score=row["anomaly_score"],
        fault_class=row["fault_class"],
        fault_probability=row["fault_probability"],
        severity=row["severity"],
        severity_level=row["severity_level"],
        rul_hours=row.get("rul_hours"),
        health_score=row["health_score"],
        explanation=row["explanation"],
        top_factors=factors,
    )


def get_agent(request: Request) -> httpx.AsyncClient:
    agent: httpx.AsyncClient = request.app.state.agent
    return agent


def get_store(request: Request) -> ReadingQueries:
    store: ReadingQueries = request.app.state.store
    return store


Store = Annotated[ReadingQueries, Depends(get_store)]
DeviceId = Annotated[str, PathParam(pattern=ID_PATTERN, examples=["motor-1"])]


def unavailable(exc: StorageError) -> HTTPException:
    log.warning("query failed", extra={"error": str(exc)})
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "database unavailable")


def create_app(settings: Settings) -> FastAPI:
    registry = load_registry(settings.registry_path) if settings.registry_path else None

    async def plant_devices(store: ReadingQueries) -> list[str]:
        """The registered motors (shown even when silent); without a registry, whatever reports."""
        if registry is not None:
            return registry.device_ids()
        return await store.device_ids()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        store = InfluxStore(
            settings.influx_url, settings.influx_token.get_secret_value(), settings.influx_database
        )
        app.state.store = store
        # The assistant can take a while (several model and tool calls): generous read timeout.
        app.state.agent = httpx.AsyncClient(
            base_url=settings.agent_url, timeout=httpx.Timeout(120, connect=5)
        )
        yield
        await store.close()
        await app.state.agent.aclose()

    app = FastAPI(title="IIoT Data Hub API", version="0.2.0", lifespan=lifespan)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if not request.url.path.startswith(("/docs", "/redoc")):  # Swagger UI needs inline JS
            response.headers.update(SECURITY_HEADERS)
        return response

    @app.get("/healthz", tags=["health"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", tags=["health"])
    async def readyz(store: Store, response: Response) -> dict[str, bool]:
        ok = await store.ping()
        if not ok:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"database_reachable": ok}

    @app.get("/api/v1/motors", tags=["motors"])
    async def list_motors(store: Store) -> MotorList:
        try:
            return MotorList(motors=await plant_devices(store))
        except StorageError as exc:
            raise unavailable(exc) from exc

    @app.get("/api/v1/motors/{device_id}/latest", tags=["motors"])
    async def latest(device_id: DeviceId, store: Store) -> LatestReadings:
        try:
            rows = await store.latest_readings(device_id)
        except StorageError as exc:
            raise unavailable(exc) from exc
        if not rows:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no recent data for {device_id}")
        return LatestReadings(device_id=device_id, values=to_values(rows, settings.stale_after_s))

    @app.get("/api/v1/motors/{device_id}/prediction", tags=["motors"])
    async def prediction(device_id: DeviceId, store: Store) -> PredictionView:
        try:
            row = await store.latest_prediction(device_id)
        except StorageError as exc:
            raise unavailable(exc) from exc
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no recent prediction for {device_id}")
        return to_prediction(row)

    @app.get("/api/v1/motors/{device_id}/history", tags=["motors"])
    async def history(
        device_id: DeviceId,
        store: Store,
        metric: Metric,
        minutes: Annotated[int, Query(ge=1, le=24 * 60)] = 15,
    ) -> History:
        bin_s = max(1, minutes * 60 // 180)  # about 180 points per chart, whatever the range
        try:
            rows = await store.history(device_id, metric.value, minutes, bin_s)
        except StorageError as exc:
            raise unavailable(exc) from exc
        return History(
            device_id=device_id,
            metric=metric,
            minutes=minutes,
            bin_s=bin_s,
            points=[HistoryPoint(t=parse_influx_time(r["t"]), v=r["v"]) for r in rows],
        )

    @app.get("/api/v1/overview", tags=["motors"])
    async def overview(store: Store) -> Overview:
        """Everything the dashboard's main page needs, in one request."""
        try:
            devices = await plant_devices(store)
            readings = await asyncio.gather(*(store.latest_readings(d) for d in devices))
            predictions = await asyncio.gather(*(store.latest_prediction(d) for d in devices))
        except StorageError as exc:
            raise unavailable(exc) from exc
        return Overview(
            motors=[
                MotorSummary(
                    device_id=d,
                    values=to_values(rows, settings.stale_after_s),
                    prediction=to_prediction(p) if p else None,
                )
                for d, rows, p in zip(devices, readings, predictions, strict=True)
            ]
        )

    @app.post("/api/v1/agent/chat", tags=["assistant"])
    async def agent_chat(
        agent: Annotated[httpx.AsyncClient, Depends(get_agent)],
        body: Annotated[
            dict[str, Any], Body(examples=[{"message": "What is the status of Motor 3?"}])
        ],
    ) -> JSONResponse:
        """Ask the maintenance assistant. Limits and audit are enforced by the agent service."""
        try:
            response = await agent.post("/chat", json=body)
        except httpx.HTTPError as exc:
            log.warning("assistant unreachable", extra={"error": repr(exc)})
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "The assistant is not reachable."
            ) from exc
        return JSONResponse(status_code=response.status_code, content=response.json())

    return app
