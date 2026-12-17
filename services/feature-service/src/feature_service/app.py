"""Feature service: subscribe to readings, publish and store window features.

iiot/v1/readings/+  --ReadingBatch-->  FeatureEngine  --FeatureVector-->  iiot/v1/features/{id}
                                                                  \\-->  InfluxDB "features"
"""

import asyncio
import contextlib
import logging
import random
from collections.abc import AsyncIterator
from datetime import timedelta

import aiomqtt
from fastapi import FastAPI, Response, status
from pydantic import ValidationError

from feature_service.config import Settings
from feature_service.engine import FeatureEngine
from iiot_common.messages import (
    FEATURES_TOPIC,
    READINGS_TOPIC,
    FeatureVector,
    ReadingBatch,
    device_from_topic,
)
from iiot_common.storage import InfluxStore
from iiot_common.writer import BufferedWriter

log = logging.getLogger("feature_service")
SUBSCRIPTION = READINGS_TOPIC.format(device_id="+")
MAX_MESSAGE_BYTES = 256 * 1024
MAX_BACKOFF_S = 30.0


class Stats:
    def __init__(self) -> None:
        self.connected = False
        self.batches = 0
        self.rejected = 0
        self.published = 0


def parse(topic: str, payload: bytes) -> ReadingBatch:
    if len(payload) > MAX_MESSAGE_BYTES:
        raise ValueError("message too large")
    batch = ReadingBatch.model_validate_json(payload)
    if batch.device_id != device_from_topic(topic, READINGS_TOPIC):
        raise ValueError("batch device does not match topic")
    return batch


async def run_pipeline(
    settings: Settings, engine: FeatureEngine, writer: BufferedWriter[FeatureVector], stats: Stats
) -> None:
    attempt = 0
    while True:
        try:
            async with aiomqtt.Client(
                hostname=settings.mqtt_host,
                port=settings.mqtt_port,
                username=settings.mqtt_username,
                password=settings.mqtt_password.get_secret_value(),
                identifier="feature-service",
            ) as client:
                await client.subscribe(SUBSCRIPTION, qos=1)
                stats.connected, attempt = True, 0
                log.info("subscribed", extra={"topic": SUBSCRIPTION})
                async for message in client.messages:
                    try:
                        batch = parse(str(message.topic), bytes(message.payload))
                    except (ValidationError, ValueError) as exc:
                        stats.rejected += 1
                        log.warning(
                            "rejected batch",
                            extra={"topic": str(message.topic), "error": str(exc)[:200]},
                        )
                        continue
                    stats.batches += 1
                    vector = engine.add(batch)
                    if vector is None:
                        continue
                    writer.add([vector])
                    topic = FEATURES_TOPIC.format(device_id=vector.device_id)
                    await client.publish(topic, vector.model_dump_json(), qos=1)
                    stats.published += 1
        except aiomqtt.MqttError as exc:
            stats.connected = False
            delay = min(2**attempt, MAX_BACKOFF_S) + random.uniform(0, 1)  # noqa: S311
            attempt += 1
            log.warning("broker unavailable, retrying", extra={"error": str(exc), "delay_s": delay})
            await asyncio.sleep(delay)


async def flush_periodically(writer: BufferedWriter[FeatureVector]) -> None:
    while True:
        await writer.flush()
        await asyncio.sleep(1.0)


def create_app(settings: Settings) -> FastAPI:
    engine = FeatureEngine(
        timedelta(seconds=settings.window_s),
        timedelta(seconds=settings.hop_s),
        settings.min_samples,
    )
    store = InfluxStore(
        settings.influx_url, settings.influx_token.get_secret_value(), settings.influx_database
    )
    writer: BufferedWriter[FeatureVector] = BufferedWriter(store.write_features, 10_000)
    stats = Stats()

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        tasks = [
            asyncio.create_task(run_pipeline(settings, engine, writer, stats), name="pipeline"),
            asyncio.create_task(flush_periodically(writer), name="flush"),
        ]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await writer.flush()
            await store.close()

    app = FastAPI(title="Feature service", lifespan=lifespan)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(response: Response) -> dict[str, bool]:
        checks = {"mqtt_connected": stats.connected, "database_reachable": await store.ping()}
        if not all(checks.values()):
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return checks

    @app.get("/stats")
    async def get_stats() -> dict[str, object]:
        return {
            "batches": stats.batches,
            "rejected": stats.rejected,
            "clock_resets": engine.clock_resets,
            "dropped_late": engine.dropped_late,
            "feature_vectors": stats.published,
            "devices": engine.devices(),
            "written": writer.written,
            "pending": writer.pending,
        }

    return app
