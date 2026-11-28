"""North-facing API: serves the latest readings to the web page (and later to agents).

The storage object is created in the app's lifespan and handed to endpoints through a
FastAPI *dependency* (`get_store`). Tests replace that dependency with a fake, so endpoint
logic is tested without a database.
"""

import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Protocol

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi import Path as PathParam
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from api_gateway.config import Settings
from api_gateway.models import LatestReadings, LatestValue, MotorList
from iiot_common.reading import ID_PATTERN, Quality
from iiot_common.storage import InfluxStore, StorageError

log = logging.getLogger("api_gateway")
STATIC_DIR = Path(__file__).parent / "static"

# Browser security headers. The CSP only allows scripts and styles from our own origin,
# which blocks injected inline scripts (cross-site scripting).
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class ReadingQueries(Protocol):
    async def ping(self) -> bool: ...
    async def latest_readings(
        self, device_id: str, lookback_s: int = 300
    ) -> Sequence[dict[str, Any]]: ...
    async def device_ids(self, lookback_s: int = 3600) -> list[str]: ...


def parse_influx_time(value: str) -> datetime:
    """InfluxDB returns UTC timestamps without a timezone suffix; make them explicit."""
    ts = datetime.fromisoformat(value)
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def get_store(request: Request) -> ReadingQueries:
    store: ReadingQueries = request.app.state.store
    return store


Store = Annotated[ReadingQueries, Depends(get_store)]
DeviceId = Annotated[str, PathParam(pattern=ID_PATTERN, examples=["motor-1"])]


def create_app(settings: Settings) -> FastAPI:
    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        store = InfluxStore(
            settings.influx_url, settings.influx_token.get_secret_value(), settings.influx_database
        )
        app.state.store = store
        yield
        await store.close()

    app = FastAPI(title="IIoT Data Hub API", version="0.1.0", lifespan=lifespan)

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
            return MotorList(motors=await store.device_ids())
        except StorageError as exc:
            log.warning("query failed", extra={"error": str(exc)})
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "database unavailable"
            ) from exc

    @app.get("/api/v1/motors/{device_id}/latest", tags=["motors"])
    async def latest(device_id: DeviceId, store: Store) -> LatestReadings:
        try:
            rows = await store.latest_readings(device_id)
        except StorageError as exc:
            log.warning("query failed", extra={"error": str(exc), "device_id": device_id})
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "database unavailable"
            ) from exc
        if not rows:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no recent data for {device_id}")
        now = datetime.now(UTC)
        values = []
        for row in rows:
            ts = parse_influx_time(row["time"])
            age_s = (now - ts).total_seconds()
            quality = Quality(row["quality"])
            if age_s > settings.stale_after_s and quality is Quality.GOOD:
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
        return LatestReadings(device_id=device_id, values=values)

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
