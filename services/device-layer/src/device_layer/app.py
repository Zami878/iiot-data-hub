"""Device Layer service: adapters -> buffered writer -> InfluxDB, plus health endpoints.

Two health endpoints, because they answer different questions:
- `/healthz` (liveness): is the process alive? If not, restart it.
- `/readyz` (readiness): can it do its job right now (broker connected, database reachable)?
  If not, don't restart it (it will recover on its own), but report it as not ready.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass

from fastapi import FastAPI, Response, status

from device_layer.adapters.mqtt import MqttAdapter
from device_layer.config import Settings
from device_layer.writer import BufferedWriter
from iiot_common.storage import InfluxStore

log = logging.getLogger("device_layer")


@dataclass
class Runtime:
    adapter: MqttAdapter
    writer: BufferedWriter
    store: InfluxStore


async def consume(adapter: MqttAdapter, writer: BufferedWriter) -> None:
    async for batch in adapter.readings():
        writer.add(batch)


async def flush_periodically(writer: BufferedWriter, interval_s: float) -> None:
    while True:
        await writer.flush()
        await asyncio.sleep(interval_s)


def create_app(settings: Settings) -> FastAPI:
    runtime: Runtime | None = None

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        nonlocal runtime
        store = InfluxStore(
            settings.influx_url, settings.influx_token.get_secret_value(), settings.influx_database
        )
        adapter = MqttAdapter(
            settings.mqtt_host,
            settings.mqtt_port,
            settings.mqtt_username,
            settings.mqtt_password.get_secret_value(),
        )
        writer = BufferedWriter(store, settings.buffer_max_readings)
        runtime = Runtime(adapter, writer, store)
        tasks = [
            asyncio.create_task(consume(adapter, writer), name="consume"),
            asyncio.create_task(
                flush_periodically(writer, settings.flush_interval_s), name="flush"
            ),
        ]
        log.info("started")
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
        assert runtime is not None  # noqa: S101 - set by lifespan before requests are served
        checks = {
            "broker_connected": runtime.adapter.connected,
            "database_reachable": await runtime.store.ping(),
        }
        if not all(checks.values()):
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return checks

    @app.get("/stats")
    async def stats() -> dict[str, int | bool]:
        assert runtime is not None  # noqa: S101
        return {
            "written": runtime.writer.written,
            "pending": runtime.writer.pending,
            "dropped": runtime.writer.dropped,
            "rejected": runtime.adapter.rejected,
            "last_write_ok": runtime.writer.last_write_ok,
        }

    return app
