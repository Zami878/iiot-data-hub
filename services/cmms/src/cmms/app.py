"""Mock CMMS REST API (ADR-014). Internal only; every endpoint but /healthz needs the token.

GET  /parts                          stock per spare part
POST /prescriptions/evaluate         {motor_id, prediction} -> prescription with stock check
GET  /tickets?motor_id=&status=      newest first
GET  /tickets/{id}
POST /tickets                        create (reserves available parts)
POST /tickets/{id}/schedule          {start}
POST /tickets/{id}/status            {status}
"""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import AwareDatetime, BaseModel, Field

from cmms.config import Settings
from cmms.db import Store, TicketError
from cmms.rules import Prescription, load_rules, prescribe
from iiot_common.reading import ID_PATTERN

Priority = Literal["low", "medium", "high", "urgent"]
Status = Literal["open", "scheduled", "in_progress", "done", "cancelled"]
MotorId = Annotated[str, Field(pattern=ID_PATTERN)]


class PartLine(BaseModel):
    sku: Annotated[str, Field(pattern=r"^[A-Z0-9-]{3,32}$")]
    qty: Annotated[int, Field(ge=1, le=50)]


class NewTicket(BaseModel):
    motor_id: MotorId
    title: Annotated[str, Field(min_length=3, max_length=120)]
    description: Annotated[str, Field(max_length=2000)] = ""
    priority: Priority
    parts: list[PartLine] = Field(default_factory=list, max_length=20)
    downtime_hours: Annotated[float, Field(gt=0, le=240)] | None = None
    created_by: Annotated[str, Field(max_length=80)] = "unknown"


class ScheduleRequest(BaseModel):
    start: AwareDatetime


class StatusRequest(BaseModel):
    status: Status


class EvaluateRequest(BaseModel):
    motor_id: MotorId
    prediction: dict[str, Any]


def create_app(settings: Settings) -> FastAPI:
    store = Store(settings.db_path)
    store.seed_parts(settings.parts_path)
    rules = load_rules(settings.rules_path)  # invalid rules: fail at startup, loudly
    bearer = HTTPBearer(auto_error=False)

    def auth(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> None:
        given = (credentials.credentials if credentials else "").encode()
        if not secrets.compare_digest(given, settings.token.get_secret_value().encode()):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing token")

    app = FastAPI(title="Mock CMMS")

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/parts", dependencies=[Depends(auth)])
    def parts() -> list[dict[str, Any]]:
        return list(store.parts().values())

    @app.post("/prescriptions/evaluate", dependencies=[Depends(auth)])
    def evaluate(request: EvaluateRequest) -> Prescription:
        return prescribe(request.motor_id, request.prediction, rules, store.parts())

    @app.get("/tickets", dependencies=[Depends(auth)])
    def tickets(
        motor_id: Annotated[str | None, Query(pattern=ID_PATTERN)] = None,
        status_: Annotated[Status | None, Query(alias="status")] = None,
    ) -> list[dict[str, Any]]:
        return store.tickets(motor_id, status_)

    @app.get("/tickets/{ref}", dependencies=[Depends(auth)])
    def ticket(ref: str) -> dict[str, Any]:
        try:
            return store.get(ref)
        except TicketError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    @app.post("/tickets", status_code=201, dependencies=[Depends(auth)])
    def create(request: NewTicket) -> dict[str, Any]:
        try:
            return store.create_ticket(
                request.motor_id,
                request.title,
                request.description,
                request.priority,
                request.created_by,
                [p.model_dump() for p in request.parts],
                request.downtime_hours,
            )
        except TicketError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    @app.post("/tickets/{ref}/schedule", dependencies=[Depends(auth)])
    def schedule(ref: str, request: ScheduleRequest) -> dict[str, Any]:
        now = datetime.now(UTC)
        if not now - timedelta(minutes=5) <= request.start <= now + timedelta(days=30):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "start must be within the next 30 days"
            )
        try:
            return store.schedule(ref, request.start)
        except TicketError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    @app.post("/tickets/{ref}/status", dependencies=[Depends(auth)])
    def set_status(ref: str, request: StatusRequest) -> dict[str, Any]:
        try:
            return store.set_status(ref, request.status)
        except TicketError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    return app
