from datetime import UTC, datetime, timedelta

from device_layer.clock import ClockGuard
from iiot_common.reading import METRIC_UNITS, Metric, Reading

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def reading(ts: datetime, device: str = "plc-7") -> Reading:
    return Reading(
        device_id=device,
        metric=Metric.LOAD,
        value=60.0,
        unit=METRIC_UNITS[Metric.LOAD],
        ts=ts,
        source_protocol="mqtt",
    )


def test_a_device_clock_running_fast_is_restamped_with_arrival_time() -> None:
    # A PLC without NTP, steadily 5 minutes ahead: without this it would vanish from the
    # dashboard, because queries ignore rows stamped in the future.
    guard = ClockGuard()
    fixed = guard.correct([reading(NOW + timedelta(minutes=5))], NOW)
    assert fixed[0].ts == NOW
    assert guard.corrected == 1


def test_small_skew_and_past_timestamps_are_kept() -> None:
    guard = ClockGuard()
    batch = [reading(NOW + timedelta(seconds=30)), reading(NOW - timedelta(minutes=10))]
    assert guard.correct(batch, NOW) == batch
    assert guard.corrected == 0


def test_each_skewed_device_is_reported_once() -> None:
    guard = ClockGuard()
    for _ in range(3):
        guard.correct([reading(NOW + timedelta(hours=1))], NOW)
    assert guard.corrected == 3
    assert guard.skewed_devices == {"plc-7"}
