"""MQTT adapter: subscribe to device-native telemetry and normalise it.

Topic: `devices/{device_id}/telemetry`, payload: the simulator's JSON (see simulator/payload.py).
A message is rejected (logged and counted, never crashing the service) if it is not valid JSON,
misses a field, has out-of-range types, or claims a device ID different from its topic, so a
device can't write data in another device's name.
"""

import asyncio
import logging
import random
from collections.abc import AsyncGenerator

import aiomqtt
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from iiot_common.reading import ID_PATTERN, METRIC_UNITS, Metric, Reading, SourceProtocol

log = logging.getLogger("device_layer.mqtt")

SUBSCRIPTION = "devices/+/telemetry"  # "+" is an MQTT wildcard for exactly one topic level
MAX_MESSAGE_BYTES = 4096  # a telemetry message is ~200 bytes; anything huge is rejected
MAX_BACKOFF_S = 30.0

# Device-native field name -> canonical metric. Values are already in canonical units.
FIELD_MAP: dict[str, Metric] = {
    "temperature_c": Metric.TEMPERATURE,
    "vibration_mm_s": Metric.VIBRATION,
    "current_a": Metric.CURRENT,
    "speed_rpm": Metric.SPEED,
    "load_pct": Metric.LOAD,
}


class SimTelemetry(BaseModel):
    """The simulator's message format, validated before we trust anything in it."""

    model_config = ConfigDict(extra="forbid")

    device: str = Field(pattern=ID_PATTERN)
    ts: AwareDatetime
    temperature_c: float = Field(allow_inf_nan=False)
    vibration_mm_s: float = Field(allow_inf_nan=False)
    current_a: float = Field(allow_inf_nan=False)
    speed_rpm: float = Field(allow_inf_nan=False)
    load_pct: float = Field(allow_inf_nan=False)


class InvalidMessageError(ValueError):
    pass


def device_id_from_topic(topic: str) -> str:
    parts = topic.split("/")
    if len(parts) != 3 or parts[0] != "devices" or parts[2] != "telemetry":
        raise InvalidMessageError(f"unexpected topic {topic!r}")
    return parts[1]


def normalize(topic: str, payload: bytes) -> list[Reading]:
    """Turn one device-native MQTT message into canonical readings, or raise InvalidMessageError."""
    if len(payload) > MAX_MESSAGE_BYTES:
        raise InvalidMessageError(f"message too large ({len(payload)} bytes)")
    topic_device = device_id_from_topic(topic)
    try:
        msg = SimTelemetry.model_validate_json(payload)
    except ValidationError as exc:
        raise InvalidMessageError(f"invalid payload: {exc.error_count()} error(s)") from exc
    if msg.device != topic_device:
        raise InvalidMessageError(f"device {msg.device!r} does not match topic {topic_device!r}")
    return [
        Reading(
            device_id=msg.device,
            metric=metric,
            value=getattr(msg, field),
            unit=METRIC_UNITS[metric],
            ts=msg.ts,
            source_protocol=SourceProtocol.MQTT,
        )
        for field, metric in FIELD_MAP.items()
    ]


class MqttAdapter:
    name = "mqtt"

    def __init__(self, host: str, port: int, username: str, password: str) -> None:
        self._host, self._port = host, port
        self._username, self._password = username, password
        self._connected = False
        self.rejected = 0

    @property
    def connected(self) -> bool:
        return self._connected

    async def readings(self) -> AsyncGenerator[list[Reading]]:
        attempt = 0
        while True:
            try:
                async with aiomqtt.Client(
                    hostname=self._host,
                    port=self._port,
                    username=self._username,
                    password=self._password,
                    identifier="device-layer",
                    clean_session=False,  # broker keeps our QoS 1 messages while we're away
                ) as client:
                    await client.subscribe(SUBSCRIPTION, qos=1)
                    self._connected, attempt = True, 0
                    log.info("subscribed", extra={"topic": SUBSCRIPTION})
                    async for message in client.messages:
                        try:
                            yield normalize(str(message.topic), bytes(message.payload))
                        except InvalidMessageError as exc:
                            self.rejected += 1
                            log.warning(
                                "rejected message",
                                extra={"topic": str(message.topic), "reason": str(exc)},
                            )
            except aiomqtt.MqttError as exc:
                self._connected = False
                delay = min(2**attempt, MAX_BACKOFF_S) + random.uniform(0, 1)  # noqa: S311
                attempt += 1
                log.warning(
                    "broker unavailable, retrying", extra={"error": str(exc), "delay_s": delay}
                )
                await asyncio.sleep(delay)
