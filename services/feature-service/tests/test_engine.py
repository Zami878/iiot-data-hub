from datetime import UTC, datetime, timedelta
from itertools import pairwise

import pytest

from feature_service.app import parse
from feature_service.engine import FeatureEngine
from iiot_common.messages import ReadingBatch
from iiot_common.reading import METRIC_UNITS, Metric, Reading

T0 = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)


def batch(second: int, device: str = "motor-1", load: float = 60.0) -> ReadingBatch:
    readings = [
        Reading(
            device_id=device,
            metric=m,
            value=load if m is Metric.LOAD else 1.0,
            unit=METRIC_UNITS[m],
            ts=T0 + timedelta(seconds=second),
            source_protocol="mqtt",
        )
        for m in Metric
    ]
    return ReadingBatch(device_id=device, readings=readings)


def engine() -> FeatureEngine:
    return FeatureEngine(timedelta(seconds=60), timedelta(seconds=10), min_samples=30)


def test_first_vector_waits_for_enough_samples_then_every_hop() -> None:
    e = engine()
    emitted = [s for s in range(120) if e.add(batch(s)) is not None]
    assert emitted[0] == 29  # 30th sample (seconds 0..29)
    assert all(b - a == 10 for a, b in pairwise(emitted))


def test_vector_describes_the_window() -> None:
    e = engine()
    vectors = [v for s in range(90) if (v := e.add(batch(s, load=float(s)))) is not None]
    last = vectors[-1]
    assert last.window_end == T0 + timedelta(seconds=89)
    assert last.window_start == T0 + timedelta(seconds=29)
    assert last.n_samples == 60
    assert last.features["load_slope"] == pytest.approx(60.0)  # +1 % per second = 60 per minute
    assert last.features["load_max"] == 89.0


def test_devices_are_independent() -> None:
    e = engine()
    for s in range(40):
        e.add(batch(s, "motor-1"))
    assert e.add(batch(0, "motor-2")) is None  # motor-2 has only one sample
    assert e.devices() == ["motor-1", "motor-2"]


def test_parse_rejects_topic_device_mismatch() -> None:
    payload = batch(0, "motor-1").model_dump_json().encode()
    assert parse("iiot/v1/readings/motor-1", payload).device_id == "motor-1"
    with pytest.raises(ValueError, match="does not match"):
        parse("iiot/v1/readings/motor-2", payload)
    with pytest.raises(ValueError):
        parse("iiot/v1/readings/motor-1", b"{}")


def test_device_clock_jumping_back_restarts_its_window() -> None:
    # A device (or the edge host) whose clock jumps back hours, e.g. after a reboot that set the
    # hardware clock to local time. Without a reset, no window would close until event time
    # caught up with the old, future timestamps: hours with no features and no predictions.
    e = engine()
    for s in range(60):
        e.add(batch(s + 5 * 3600))  # clock 5 h ahead
    resumed = [s for s in range(60) if e.add(batch(s)) is not None]
    # 3 batches in a row behind = a real jump; the window restarts from the 3rd (s=2)
    assert resumed and resumed[0] == 2 + 29
    assert e.clock_resets == 1


def test_one_late_batch_is_dropped_without_a_reset() -> None:
    # A single batch more than a window late (a redelivered message, a delayed flush) is not a
    # clock jump: the device's live window must survive it.
    e = engine()
    emitted = [s for s in range(300, 360) if e.add(batch(s)) is not None]
    assert emitted[-1] == 359
    assert e.add(batch(0)) is None  # 5 minutes late: ignored
    after = [s for s in range(360, 370) if e.add(batch(s)) is not None]
    assert after == [369]  # on schedule: the window survived (a reset would wait 30 samples)
    assert (e.clock_resets, e.dropped_late) == (0, 1)


def test_late_batch_within_the_window_does_not_reset() -> None:
    e = engine()
    for s in range(40):
        e.add(batch(s))
    e.add(batch(15))  # a little late, but still inside the 60 s window
    assert e.clock_resets == 0
    assert e.dropped_late == 0
