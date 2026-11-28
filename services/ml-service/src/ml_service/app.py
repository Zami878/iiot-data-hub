"""ML service: features in, predictions out (ADR-010, ADR-011).

    iiot/v1/features/+ --FeatureVector--> ModelBundle.predict --Prediction--+
                                          iiot/v1/predictions/{id} (retained) <--+--> InfluxDB

Predictions are published *retained*: the broker keeps the latest one per motor and hands it to
every new subscriber immediately, so a dashboard that connects sees each motor's state at once.

REST (for on-demand use, e.g. the agent in M3):
- POST /predict   FeatureVector -> Prediction
- GET  /model     the loaded model's version, metrics and limitations
"""

import asyncio
import contextlib
import logging
import random
from collections.abc import AsyncIterator
from typing import Any

import aiomqtt
from fastapi import FastAPI, Response, status
from pydantic import ValidationError

from iiot_common.messages import (
    FEATURES_TOPIC,
    PREDICTIONS_TOPIC,
    FeatureVector,
    Prediction,
    device_from_topic,
)
from iiot_common.storage import InfluxStore
from iiot_common.writer import BufferedWriter
from ml_service.bundle import ModelBundle
from ml_service.config import Settings

log = logging.getLogger("ml_service")
SUBSCRIPTION = FEATURES_TOPIC.format(device_id="+")
MAX_MESSAGE_BYTES = 64 * 1024
MAX_BACKOFF_S = 30.0


class Stats:
    def __init__(self) -> None:
        self.connected = False
        self.predictions = 0
        self.rejected = 0
        self.errors = 0


def parse(topic: str, payload: bytes) -> FeatureVector:
    if len(payload) > MAX_MESSAGE_BYTES:
        raise ValueError("message too large")
    vector = FeatureVector.model_validate_json(payload)
    if vector.device_id != device_from_topic(topic, FEATURES_TOPIC):
        raise ValueError("vector device does not match topic")
    return vector


async def run_pipeline(
    settings: Settings, bundle: ModelBundle, writer: BufferedWriter[Prediction], stats: Stats
) -> None:
    attempt = 0
    while True:
        try:
            async with aiomqtt.Client(
                hostname=settings.mqtt_host,
                port=settings.mqtt_port,
                username=settings.mqtt_username,
                password=settings.mqtt_password.get_secret_value(),
                identifier="ml-service",
            ) as client:
                await client.subscribe(SUBSCRIPTION, qos=1)
                stats.connected, attempt = True, 0
                log.info("subscribed", extra={"topic": SUBSCRIPTION, "model": bundle.version})
                async for message in client.messages:
                    try:
                        vector = parse(str(message.topic), bytes(message.payload))
                    except (ValidationError, ValueError) as exc:
                        stats.rejected += 1
                        log.warning("rejected features", extra={"error": str(exc)[:200]})
                        continue
                    try:
                        # SHAP and LightGBM are CPU work: run them off the event loop
                        prediction = await asyncio.to_thread(bundle.predict, vector)
                    except Exception:  # one bad window must not stop the service
                        stats.errors += 1
                        log.exception("prediction failed", extra={"device_id": vector.device_id})
                        continue
                    stats.predictions += 1
                    writer.add([prediction])
                    await client.publish(
                        PREDICTIONS_TOPIC.format(device_id=prediction.device_id),
                        prediction.model_dump_json(),
                        qos=1,
                        retain=True,
                    )
        except aiomqtt.MqttError as exc:
            stats.connected = False
            delay = min(2**attempt, MAX_BACKOFF_S) + random.uniform(0, 1)  # noqa: S311
            attempt += 1
            log.warning("broker unavailable, retrying", extra={"error": str(exc), "delay_s": delay})
            await asyncio.sleep(delay)


async def flush_periodically(writer: BufferedWriter[Prediction]) -> None:
    while True:
        await writer.flush()
        await asyncio.sleep(1.0)


def create_app(settings: Settings) -> FastAPI:
    bundle = ModelBundle.load(settings.model_dir)  # refuses tampered or mismatched models
    store = InfluxStore(
        settings.influx_url, settings.influx_token.get_secret_value(), settings.influx_database
    )
    writer: BufferedWriter[Prediction] = BufferedWriter(store.write_predictions, 10_000)
    stats = Stats()

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        tasks = [
            asyncio.create_task(run_pipeline(settings, bundle, writer, stats), name="pipeline"),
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

    app = FastAPI(title="ML service", lifespan=lifespan)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(response: Response) -> dict[str, bool]:
        checks = {"mqtt_connected": stats.connected, "database_reachable": await store.ping()}
        if not all(checks.values()):
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return checks

    @app.post("/predict")
    async def predict(vector: FeatureVector) -> Prediction:
        return await asyncio.to_thread(bundle.predict, vector)

    @app.get("/model")
    async def model() -> dict[str, Any]:
        card = bundle.card
        return {
            "version": card["version"],
            "created_at": card["created_at"],
            "git_commit": card["git_commit"],
            "data": card["data"],
            "metrics_test": card["metrics_test"],
            "limitations": card["limitations"],
        }

    @app.get("/stats")
    async def get_stats() -> dict[str, object]:
        return {
            "predictions": stats.predictions,
            "rejected": stats.rejected,
            "errors": stats.errors,
            "written": writer.written,
            "pending": writer.pending,
        }

    return app
