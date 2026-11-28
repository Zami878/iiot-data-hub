"""Simulator service: tick loop + protocol servers + fault-injection API.

Endpoints:
- GET    /healthz, /readyz       liveness and readiness
- GET    /devices                every motor, its protocol and active fault
- POST   /faults                 inject a fault   {"device_id", "type", "severity", "ramp_s"}
- DELETE /faults/{device_id}     repair a motor

The fault endpoints change the simulation, so they require `Authorization: Bearer <token>`.
"""

import asyncio
import contextlib
import logging
import secrets
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from iiot_common.reading import ID_PATTERN
from simulator.config import Settings
from simulator.fleet import Fleet, Protocol
from simulator.modbus_output import ModbusOutput
from simulator.model import FaultType
from simulator.mqtt_output import MqttOutput
from simulator.opcua_output import OpcUaOutput

log = logging.getLogger("simulator")


class FaultRequest(BaseModel):
    device_id: str = Field(pattern=ID_PATTERN, examples=["motor-2"])
    type: FaultType
    severity: float = Field(gt=0, le=1, description="1 = at the point of failure once ramped")
    ramp_s: float = Field(ge=0, le=7 * 24 * 3600, description="seconds to reach full severity")


class FaultInfo(BaseModel):
    type: FaultType
    severity: float
    ramp_s: float
    current_effect: float


class DeviceInfo(BaseModel):
    device_id: str
    protocol: str
    fault: FaultInfo | None


async def tick_loop(fleet: Fleet, interval_s: float, mqtt: MqttOutput, opcua: OpcUaOutput) -> None:
    while True:
        fleet.tick(interval_s)
        mqtt.notify_tick()
        try:
            await opcua.publish()
        except Exception:  # one failed OPC UA write must not stop the simulation
            log.exception("opcua publish failed")
        await asyncio.sleep(interval_s)


def create_app(settings: Settings) -> FastAPI:
    fleet = Fleet(settings.devices, settings.seed)
    mqtt = MqttOutput(
        fleet,
        settings.mqtt_host,
        settings.mqtt_port,
        settings.mqtt_username,
        settings.mqtt_password.get_secret_value(),
    )
    modbus = ModbusOutput(fleet, settings.listen_host, settings.modbus_port)
    opcua = OpcUaOutput(fleet, settings.listen_host, settings.opcua_port)
    bearer = HTTPBearer(auto_error=False)

    def require_token(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> None:
        expected = settings.control_token.get_secret_value().encode()
        given = (credentials.credentials if credentials else "").encode()
        # compare_digest takes the same time however many characters match, so an attacker
        # can't guess the token one character at a time by measuring response times.
        if not secrets.compare_digest(given, expected):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing token")

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await opcua.start()
        tasks = [
            asyncio.create_task(tick_loop(fleet, settings.interval_s, mqtt, opcua), name="tick"),
            asyncio.create_task(mqtt.run(), name="mqtt"),
            asyncio.create_task(modbus.run(), name="modbus"),
        ]
        log.info("started", extra={"devices": settings.devices})
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await modbus.stop()
            await opcua.stop()
            log.info("stopped")

    app = FastAPI(title="Motor simulator", lifespan=lifespan)

    @app.get("/healthz", tags=["health"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", tags=["health"])
    async def readyz(response: Response) -> dict[str, bool]:
        """Ready when every protocol that has at least one motor is serving."""
        checks: dict[str, bool] = {}
        if fleet.by_protocol(Protocol.MQTT):
            checks["mqtt_connected"] = mqtt.connected
        if fleet.by_protocol(Protocol.MODBUS):
            checks["modbus_listening"] = modbus.listening
        if fleet.by_protocol(Protocol.OPCUA):
            checks["opcua_running"] = opcua.running
        if not all(checks.values()):
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return checks

    def describe(device_id: str) -> DeviceInfo:
        device = fleet.devices[device_id]
        fault = device.model.fault
        return DeviceInfo(
            device_id=device_id,
            protocol=device.protocol.value,
            fault=None
            if fault is None
            else FaultInfo(
                type=fault.type,
                severity=fault.severity,
                ramp_s=fault.ramp_s,
                current_effect=round(fault.effect(device.model.time_s), 4),
            ),
        )

    @app.get("/devices", tags=["devices"])
    async def list_devices() -> list[DeviceInfo]:
        return [describe(device_id) for device_id in fleet.devices]

    @app.post("/faults", tags=["faults"], status_code=201, dependencies=[Depends(require_token)])
    async def inject_fault(request: FaultRequest) -> DeviceInfo:
        device = fleet.devices.get(request.device_id)
        if device is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown device {request.device_id}")
        device.model.inject(request.type, request.severity, request.ramp_s)
        log.warning("fault injected", extra=request.model_dump(mode="json"))
        return describe(request.device_id)

    @app.delete("/faults/{device_id}", tags=["faults"], dependencies=[Depends(require_token)])
    async def clear_fault(device_id: str) -> DeviceInfo:
        device = fleet.devices.get(device_id)
        if device is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown device {device_id}")
        device.model.clear_fault()
        log.warning("fault cleared", extra={"device_id": device_id})
        return describe(device_id)

    return app
