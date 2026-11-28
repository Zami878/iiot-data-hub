"""MQTT output: after every tick, publish each MQTT motor's sample (QoS 1, see payload.py).

QoS 1 = "at least once": the broker acknowledges each message and the client resends if no
acknowledgement arrives. Duplicates are harmless because the database overwrites a point with
the same device, metric and timestamp. While the broker is down, samples are skipped (a real
sensor without local storage behaves the same); the Device Layer marks the data stale.
"""

import asyncio
import logging
import random

import aiomqtt

from simulator.fleet import Fleet, Protocol
from simulator.payload import build_payload, topic_for

log = logging.getLogger("simulator.mqtt")
MAX_BACKOFF_S = 30.0


class MqttOutput:
    def __init__(self, fleet: Fleet, host: str, port: int, username: str, password: str) -> None:
        self._fleet = fleet
        self._host, self._port = host, port
        self._username, self._password = username, password
        self._ticks: asyncio.Queue[None] = asyncio.Queue(maxsize=1)
        self.connected = False

    def notify_tick(self) -> None:
        """Called by the tick loop; never blocks. If we're behind, the newest tick is enough."""
        if self._ticks.empty():
            self._ticks.put_nowait(None)

    async def run(self) -> None:
        devices = self._fleet.by_protocol(Protocol.MQTT)
        if not devices:
            return
        attempt = 0
        while True:
            try:
                async with aiomqtt.Client(
                    hostname=self._host,
                    port=self._port,
                    username=self._username,
                    password=self._password,
                    identifier="simulator",
                ) as client:
                    self.connected, attempt = True, 0
                    log.info("connected to broker", extra={"host": self._host})
                    while True:
                        await self._ticks.get()
                        for device in devices:
                            if device.latest is None or device.latest_ts is None:
                                continue
                            payload = build_payload(
                                device.device_id, device.latest_ts, device.latest
                            )
                            await client.publish(topic_for(device.device_id), payload, qos=1)
            except aiomqtt.MqttError as exc:
                self.connected = False
                # Exponential backoff with jitter: 1, 2, 4 ... 30 s plus a random extra.
                delay = min(2**attempt, MAX_BACKOFF_S) + random.uniform(0, 1)  # noqa: S311
                attempt += 1
                log.warning(
                    "broker unavailable, retrying", extra={"error": str(exc), "delay_s": delay}
                )
                await asyncio.sleep(delay)
