import math
from datetime import UTC, datetime, timedelta

import pytest

from iiot_common.features import FEATURE_NAMES, SlidingWindow, metric_features
from iiot_common.reading import METRIC_UNITS, Metric, Quality, Reading

T0 = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)


def test_feature_names_are_stable() -> None:
    # 5 metrics x 5 statistics + 3 vibration extras; renaming one breaks trained models
    assert len(FEATURE_NAMES) == 28
    assert len(set(FEATURE_NAMES)) == 28
    assert "vibration_kurtosis" in FEATURE_NAMES
    assert "temperature_slope" in FEATURE_NAMES


def test_basic_statistics_by_hand() -> None:
    f = metric_features(Metric.TEMPERATURE, [0, 30, 60], [40.0, 50.0, 60.0])
    assert f["temperature_mean"] == 50.0
    assert f["temperature_min"] == 40.0
    assert f["temperature_max"] == 60.0
    assert f["temperature_std"] == pytest.approx(math.sqrt(200 / 3), abs=1e-6)
    assert f["temperature_slope"] == pytest.approx(20.0)  # +20 degrees per minute


def test_vibration_extras() -> None:
    f = metric_features(Metric.VIBRATION, [0, 1, 2, 3], [1.0, 1.0, 1.0, 5.0])
    assert f["vibration_rms"] == pytest.approx(math.sqrt(28 / 4))
    assert f["vibration_p2p"] == 4.0
    assert f["vibration_kurtosis"] > -1  # one spike: peaky signal
    flat = metric_features(Metric.VIBRATION, [0, 1], [2.0, 2.0])
    assert flat["vibration_kurtosis"] == 0.0  # defined as 0 when there is no spread
    assert flat["vibration_slope"] == 0.0


def readings_at(second: int, value: float = 1.0, quality: Quality = Quality.GOOD) -> list[Reading]:
    return [
        Reading(
            device_id="motor-1",
            metric=m,
            value=value,
            unit=METRIC_UNITS[m],
            ts=T0 + timedelta(seconds=second),
            quality=quality,
            source_protocol="mqtt",
        )
        for m in Metric
    ]


def test_window_keeps_only_the_last_minute_of_good_readings() -> None:
    window = SlidingWindow(timedelta(seconds=60))
    for second in range(100):
        window.add(readings_at(second))
    window.add(readings_at(100, quality=Quality.STALE))  # ignored
    assert window.counts()[Metric.LOAD] == 60  # seconds 40..99
    features, n = window.features(min_samples=30)  # type: ignore[misc]
    assert n == 60
    assert set(features) == set(FEATURE_NAMES)


def test_window_needs_enough_samples() -> None:
    window = SlidingWindow(timedelta(seconds=60))
    for second in range(10):
        window.add(readings_at(second))
    assert window.features(min_samples=30) is None
