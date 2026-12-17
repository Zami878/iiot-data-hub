"""Device Layer service: protocol adapters -> buffered writer -> InfluxDB, plus health endpoints.

Every adapter (MQTT, Modbus, OPC UA) yields canonical Readings; one consumer task per adapter
feeds them into the shared BufferedWriter. Two health endpoints answer different questions:
- `/healthz` (liveness): is the process alive? If not, restart it.
- `/readyz` (readiness): is every adapter connected and the database reachable right now?
  If not, don't restart it (it reconnects on its own), but report it as not ready.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime

from fastapi import FastAPI, Response, status

from device_layer.adapters.base import Adapter
from device_layer.adapters.modbus import ModbusAdapter
from device_layer.adapters.mqtt import MqttAdapter
from device_layer.adapters.opcua import OpcUaAdapter
from device_layer.clock import ClockGuard
from device_layer.config import Settings
from device_layer.republisher import Republisher
from iiot_common.reading import Reading
from iiot_common.registry import load_registry
from iiot_common.storage import InfluxStore
from iiot_common.writer import BufferedWriter

log = logging.getLogger("device_layer")


async def consume(
    adapter: Adapter,
    writer: BufferedWriter[Reading],
    republisher: Republisher,
    clock: ClockGuard,
) -> None:
    async for raw in adapter.readings():
        batch = clock.correct(raw, datetime.now(UTC))  # devices whose clock runs ahead
        writer.add(batch)  # store everything (raw history)
        republisher.offer(batch)  # and feed the live analytics


async def flush_periodically(writer: BufferedWriter[Reading], interval_s: float) -> None:
    while True:
        await writer.flush()
        await asyncio.sleep(interval_s)


def create_app(settings: Settings) -> FastAPI:
    registry = load_registry(settings.registry_path)  # invalid registry: fail now, loudly
    store = InfluxStore(
        settings.influx_url, settings.influx_token.get_secret_value(), settings.influx_database
    )
    writer: BufferedWriter[Reading] = BufferedWriter(
        store.write_readings, settings.buffer_max_readings
    )
    mqtt = MqttAdapter(
        settings.mqtt_host,
        settings.mqtt_port,
        settings.mqtt_username,
        settings.mqtt_password.get_secret_value(),
    )
    clock = ClockGuard()
    republisher = Republisher(
        settings.mqtt_host,
        settings.mqtt_port,
        settings.mqtt_username,
        settings.mqtt_password.get_secret_value(),
    )
    modbus = ModbusAdapter(registry.modbus())
    opcua = OpcUaAdapter(registry.opcua())
    adapters: list[Adapter] = [mqtt]
    if registry.modbus():
        adapters.append(modbus)
    if registry.opcua():
        adapters.append(opcua)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        tasks = [
            asyncio.create_task(consume(a, writer, republisher, clock), name=f"consume-{a.name}")
            for a in adapters
        ]
        tasks.append(asyncio.create_task(republisher.run(), name="republish"))
        tasks.append(
            asyncio.create_task(flush_periodically(writer, settings.flush_interval_s), name="flush")
        )
        log.info(
            "started",
            extra={"adapters": [a.name for a in adapters], "registered": len(registry.devices)},
        )
        try:
            yield
        finally:  # graceful shutdown: stop consuming, write what we still hold, close the client
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await writer.flush()
            await store.close()
            log.info("stopped", extra={"unwritten": writer.pending})

    app = FastAPI(title="Device Layer", lifespan=lifespan)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(response: Response) -> dict[str, bool]:
        checks = {f"{a.name}_connected": a.connected for a in adapters}
        checks["publisher_connected"] = republisher.connected
        checks["database_reachable"] = await store.ping()
        if not all(checks.values()):
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return checks

    @app.get("/stats")
    async def stats() -> dict[str, object]:
        return {
            "written": writer.written,
            "pending": writer.pending,
            "dropped": writer.dropped,
            "rejected": mqtt.rejected,
            "republished_batches": republisher.published,
            "clock_corrected": clock.corrected,
            "clock_skewed_devices": sorted(clock.skewed_devices),
            "republish_dropped": republisher.dropped,
            "modbus_poll_errors": modbus.poll_errors,
            "last_write_ok": writer.last_write_ok,
            "devices_online": modbus.device_status() | opcua.device_status(),
        }

    return app
