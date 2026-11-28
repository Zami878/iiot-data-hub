import json

import pytest

from device_layer.adapters.mqtt import InvalidMessageError, normalize
from iiot_common.reading import Metric, SourceProtocol

TOPIC = "devices/motor-1/telemetry"


def payload(**overrides: object) -> bytes:
    body: dict[str, object] = {
        "device": "motor-1",
        "ts": "2026-11-29T10:00:00+00:00",
        "temperature_c": 55.1,
        "vibration_mm_s": 1.4,
        "current_a": 11.8,
        "speed_rpm": 1474.0,
        "load_pct": 65.0,
    }
    body.update(overrides)
    return json.dumps(body).encode()


def test_one_message_becomes_five_canonical_readings() -> None:
    readings = {r.metric: r for r in normalize(TOPIC, payload())}
    assert set(readings) == set(Metric)
    assert readings[Metric.TEMPERATURE].value == 55.1
    assert readings[Metric.TEMPERATURE].unit == "degC"
    assert readings[Metric.SPEED].unit == "rpm"
    assert all(r.source_protocol is SourceProtocol.MQTT for r in readings.values())
    assert all(r.device_id == "motor-1" for r in readings.values())


@pytest.mark.parametrize(
    ("topic", "body"),
    [
        (TOPIC, b"not json"),
        (TOPIC, payload(temperature_c="hot")),
        (TOPIC, payload(ts="2026-11-29T10:00:00")),  # no timezone
        (TOPIC, payload(unexpected=1)),
        (TOPIC, json.dumps({"device": "motor-1"}).encode()),  # fields missing
        ("devices/motor-2/telemetry", payload()),  # claims to be another device
        ("devices/motor-1/other", payload()),
        ("devices/a/b/telemetry", payload()),
        (TOPIC, payload(device="Motor 1")),
        (TOPIC, b"{" + b" " * 5000 + b"}"),  # oversized
    ],
)
def test_bad_messages_are_rejected(topic: str, body: bytes) -> None:
    with pytest.raises(InvalidMessageError):
        normalize(topic, body)
