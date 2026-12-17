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
from pydantic import BaseModel, StringConstraints

from api_gateway.alerts import AlertEpisode, alert_episodes
from api_gateway.auth import (
    COOKIE,
    LoginLimiter,
    Sessions,
    User,
    UserStore,
    current_user,
    make_middleware,
    require,
)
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
    async def fault_predictions(self, hours: int = 24) -> list[Row]: ...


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


def get_cmms(request: Request) -> httpx.AsyncClient:
    cmms: httpx.AsyncClient = request.app.state.cmms
    return cmms


def get_vision(request: Request) -> httpx.AsyncClient:
    vision: httpx.AsyncClient = request.app.state.vision
    return vision


def get_agent(request: Request) -> httpx.AsyncClient:
    agent: httpx.AsyncClient = request.app.state.agent
    return agent


def get_store(request: Request) -> ReadingQueries:
    store: ReadingQueries = request.app.state.store
    return store


Store = Annotated[ReadingQueries, Depends(get_store)]
Cmms = Annotated[httpx.AsyncClient, Depends(get_cmms)]
Agent = Annotated[httpx.AsyncClient, Depends(get_agent)]
Vision = Annotated[httpx.AsyncClient, Depends(get_vision)]
MAX_UPLOAD_BYTES = 1_000_000
DeviceId = Annotated[str, PathParam(pattern=ID_PATTERN, examples=["motor-1"])]


def unavailable(exc: StorageError) -> HTTPException:
    log.warning("query failed", extra={"error": str(exc)})
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "database unavailable")


class LoginRequest(BaseModel):
    username: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


def create_app(settings: Settings) -> FastAPI:
    sessions: Sessions | None = None
    users: UserStore | None = None
    if settings.auth_required:
        if not (settings.users_path and settings.jwt_secret):
            raise RuntimeError("auth is required: set API_USERS_PATH and API_JWT_SECRET (make env)")
        users = UserStore(settings.users_path)
        sessions = Sessions(settings.jwt_secret.get_secret_value(), settings.session_hours)
    limiter = LoginLimiter()
    service_token = settings.service_token.get_secret_value() if settings.service_token else None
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
        token = settings.cmms_token.get_secret_value() if settings.cmms_token else ""
        app.state.cmms = httpx.AsyncClient(
            base_url=settings.cmms_url, timeout=10, headers={"Authorization": f"Bearer {token}"}
        )
        app.state.vision = httpx.AsyncClient(base_url=settings.vision_url, timeout=10)
        app.state.edge = httpx.AsyncClient(timeout=3)
        yield
        await app.state.edge.aclose()
        await app.state.vision.aclose()
        await store.close()
        await app.state.agent.aclose()
        await app.state.cmms.aclose()

    app = FastAPI(title="IIoT Data Hub API", version="0.2.0", lifespan=lifespan)
    app.middleware("http")(make_middleware(sessions, service_token))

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

    @app.post("/api/v1/auth/login", tags=["auth"])
    async def login(body: LoginRequest, request: Request, response: Response) -> dict[str, str]:
        """Check username and password; on success set the session cookie (ADR-016)."""
        if users is None or sessions is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "login is disabled")
        client = request.client.host if request.client else "unknown"
        keys = (f"user:{body.username}", f"ip:{client}")
        if limiter.blocked(*keys):
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Too many failed sign-ins. Try again in a few minutes.",
            )
        user = users.verify(body.username, body.password)
        if user is None:
            limiter.failed(*keys)
            log.warning("sign-in failed", extra={"username": body.username[:64], "client": client})
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password.")
        response.set_cookie(
            COOKIE,
            sessions.issue(user),
            max_age=int(settings.session_hours * 3600),
            httponly=True,
            samesite="strict",
            secure=settings.cookie_secure,
            path="/",
        )
        log.info("signed in", extra={"username": user.username, "role": user.role})
        return {"username": user.username, "role": user.role}

    @app.post("/api/v1/auth/logout", tags=["auth"])
    async def logout(response: Response) -> dict[str, str]:
        response.delete_cookie(
            COOKIE, path="/", samesite="strict", httponly=True, secure=settings.cookie_secure
        )
        return {"status": "signed out"}

    @app.get("/api/v1/auth/me", tags=["auth"])
    async def me(user: Annotated[User, Depends(current_user)]) -> dict[str, str]:
        return {"username": user.username, "role": user.role}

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

    async def forward(
        client: httpx.AsyncClient, method: str, path: str, **kwargs: Any
    ) -> JSONResponse:
        """Pass a request through to an internal service, keeping its status and JSON body."""
        try:
            response = await client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            log.warning("upstream unreachable", extra={"path": path, "error": repr(exc)})
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "A backend service is not reachable."
            ) from exc
        return JSONResponse(status_code=response.status_code, content=response.json())

    @app.get("/api/v1/alerts", tags=["motors"])
    async def alerts(
        store: Store, hours: Annotated[int, Query(ge=1, le=168)] = 24
    ) -> list[AlertEpisode]:
        """Fault episodes over the last `hours`, newest first (flicker merged, blips dropped)."""
        try:
            rows = await store.fault_predictions(hours)
        except StorageError as exc:
            raise unavailable(exc) from exc
        for row in rows:
            row["ts"] = parse_influx_time(row["time"])
        return alert_episodes(rows, datetime.now(UTC))[:100]

    @app.get("/api/v1/edge", tags=["motors"])
    async def edge(request: Request) -> dict[str, Any]:
        """Counters from the edge Device Layer and the Feature Service; null if unreachable."""
        client: httpx.AsyncClient = request.app.state.edge

        async def stats(url: str) -> dict[str, Any] | None:
            try:
                response = await client.get(f"{url}/stats")
                response.raise_for_status()
                body: dict[str, Any] = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("edge stats unavailable", extra={"url": url, "error": repr(exc)})
                return None
            return body

        device_layer, features = await asyncio.gather(
            stats(settings.device_layer_url), stats(settings.feature_url)
        )
        return {"device_layer": device_layer, "feature_service": features}

    @app.get("/api/v1/motors/{device_id}/prescription", tags=["maintenance"])
    async def prescription(device_id: DeviceId, store: Store, cmms: Cmms) -> JSONResponse:
        """What to do about a motor: its latest prediction run through the CMMS rules (ADR-014)."""
        try:
            row = await store.latest_prediction(device_id)
        except StorageError as exc:
            raise unavailable(exc) from exc
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no recent prediction for {device_id}")
        prediction = to_prediction(row).model_dump(mode="json")
        return await forward(
            cmms,
            "POST",
            "/prescriptions/evaluate",
            json={"motor_id": device_id, "prediction": prediction},
        )

    @app.get("/api/v1/tickets", tags=["maintenance"])
    async def tickets(
        cmms: Cmms,
        motor_id: Annotated[str | None, Query(pattern=ID_PATTERN)] = None,
        status_: Annotated[str | None, Query(alias="status", pattern=r"^[a-z_]{2,20}$")] = None,
    ) -> JSONResponse:
        params = {k: v for k, v in {"motor_id": motor_id, "status": status_}.items() if v}
        return await forward(cmms, "GET", "/tickets", params=params)

    @app.get("/api/v1/parts", tags=["maintenance"])
    async def parts(cmms: Cmms) -> JSONResponse:
        return await forward(cmms, "GET", "/parts")

    @app.get("/api/v1/vision/inspections", tags=["quality"])
    async def vision_inspections(
        vision: Vision, limit: Annotated[int, Query(ge=1, le=50)] = 20
    ) -> JSONResponse:
        """Recent inspections of the Line A camera (and uploads), newest first."""
        return await forward(vision, "GET", "/inspections", params={"limit": limit})

    @app.get("/api/v1/vision/stats", tags=["quality"])
    async def vision_stats(vision: Vision) -> JSONResponse:
        return await forward(vision, "GET", "/stats")

    @app.get("/api/v1/vision/images/{record_id}.png", tags=["quality"])
    async def vision_image(
        vision: Vision, record_id: Annotated[str, PathParam(pattern=r"^part-[0-9]{6,}$")]
    ) -> Response:
        try:
            upstream = await vision.get(f"/inspections/{record_id}.png")
        except httpx.HTTPError as exc:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "Vision service not reachable."
            ) from exc
        if upstream.status_code != 200:
            raise HTTPException(upstream.status_code, "image not available")
        return Response(
            upstream.content, media_type="image/png", headers={"Cache-Control": "max-age=3600"}
        )

    @app.post("/api/v1/vision/inspect", tags=["quality"])
    async def vision_inspect(
        request: Request, vision: Vision, _: Annotated[User, Depends(require("maintenance"))]
    ) -> JSONResponse:
        """Inspect an uploaded PNG (max 1 MB)."""
        data = await request.body()
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "image larger than 1 MB")
        return await forward(
            vision, "POST", "/inspect", content=data, headers={"Content-Type": "image/png"}
        )

    @app.get("/api/v1/agent/proposals", tags=["assistant"])
    async def proposals(agent: Agent) -> JSONResponse:
        """Actions the assistant proposed that wait for a person's decision."""
        return await forward(agent, "GET", "/proposals")

    @app.post("/api/v1/agent/proposals/{proposal_id}/{decision}", tags=["assistant"])
    async def decide(
        agent: Agent,
        user: Annotated[User, Depends(require("maintenance"))],
        proposal_id: Annotated[str, PathParam(pattern=r"^P-[0-9a-f]{8}$")],
        decision: Annotated[str, PathParam(pattern=r"^(approve|reject)$")],
    ) -> JSONResponse:
        """Approve (run exactly as proposed) or reject an assistant proposal (ADR-014)."""
        return await forward(
            agent,
            "POST",
            f"/proposals/{proposal_id}/{decision}",
            headers={"X-Authenticated-User": user.username},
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
