"""Republish canonical readings on the internal MQTT bus (ADR-011): iiot/v1/readings/{device_id}.

This is how analytics services receive data without knowing anything about Modbus or OPC UA.
Publishing is best-effort and never slows down ingestion: batches wait in a bounded queue, and if
the broker is unreachable for long, the oldest batches are dropped and counted. Readings are still
written to InfluxDB in any case; only the live analytics miss them.
"""

import asyncio
import logging
import random
from collections.abc import Iterable
from itertools import groupby

import aiomqtt

from iiot_common.messages import READINGS_TOPIC, ReadingBatch
from iiot_common.reading import Reading

log = logging.getLogger("device_layer.republisher")
MAX_BACKOFF_S = 30.0


def batches_by_device(readings: Iterable[Reading]) -> list[ReadingBatch]:
    ordered = sorted(readings, key=lambda r: r.device_id)
    return [
        ReadingBatch(device_id=device_id, readings=list(group))
        for device_id, group in groupby(ordered, key=lambda r: r.device_id)
    ]


class Republisher:
    def __init__(
        self, host: str, port: int, username: str, password: str, max_batches: int = 5000
    ) -> None:
        self._host, self._port = host, port
        self._username, self._password = username, password
        self._queue: asyncio.Queue[ReadingBatch] = asyncio.Queue(maxsize=max_batches)
        self.connected = False
        self.published = 0
        self.dropped = 0

    def offer(self, readings: Iterable[Reading]) -> None:
        for batch in batches_by_device(readings):
            if self._queue.full():
                self._queue.get_nowait()
                self.dropped += 1
            self._queue.put_nowait(batch)

    async def run(self) -> None:
        attempt = 0
        while True:
            try:
                async with aiomqtt.Client(
                    hostname=self._host,
                    port=self._port,
                    username=self._username,
                    password=self._password,
                    identifier="device-layer-publisher",
                ) as client:
                    self.connected, attempt = True, 0
                    while True:
                        batch = await self._queue.get()
                        topic = READINGS_TOPIC.format(device_id=batch.device_id)
                        await client.publish(topic, batch.model_dump_json(), qos=1)
                        self.published += 1
            except aiomqtt.MqttError as exc:
                self.connected = False
                delay = min(2**attempt, MAX_BACKOFF_S) + random.uniform(0, 1)  # noqa: S311
                attempt += 1
                log.warning(
                    "publisher disconnected, retrying", extra={"error": str(exc), "delay_s": delay}
                )
                await asyncio.sleep(delay)
