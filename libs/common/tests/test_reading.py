from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from iiot_common.reading import Metric, Quality, Reading, SourceProtocol


def make(**overrides: object) -> Reading:
    data: dict[str, object] = {
        "device_id": "motor-1",
        "metric": "temperature",
        "value": 41.5,
        "unit": "degC",
        "ts": "2026-11-29T10:00:00Z",
        "source_protocol": "mqtt",
    }
    data.update(overrides)
    return Reading.model_validate(data)


def test_valid_reading_has_defaults() -> None:
    r = make()
    assert r.metric is Metric.TEMPERATURE
    assert r.quality is Quality.GOOD
    assert r.source_protocol is SourceProtocol.MQTT
    assert r.schema_version == 1


def test_timestamp_is_converted_to_utc() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    r = make(ts=datetime(2026, 11, 29, 15, 30, tzinfo=ist))
    assert r.ts == datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
    assert r.ts.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("ts", "2026-11-29T10:00:00"),  # no timezone: ambiguous, rejected
        ("device_id", "Motor 1"),  # uppercase and space not allowed
        ("device_id", "motor/1"),  # slash would break MQTT topics
        ("metric", "humidity"),  # unknown metric
        ("quality", "excellent"),
        ("source_protocol", "http"),
        ("value", float("nan")),
        ("value", float("inf")),
        ("unit", "degF"),  # wrong unit for temperature
        ("schema_version", 2),
    ],
)
def test_invalid_values_are_rejected(field: str, bad_value: object) -> None:
    with pytest.raises(ValidationError):
        make(**{field: bad_value})


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        make(extra_field=1)
