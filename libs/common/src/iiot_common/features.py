"""Window features: turn the last 60 s of a motor's readings into a fixed set of numbers.

ML models need a fixed-size input, not a stream. A *sliding window* collects each metric's recent
values; every 10 s we summarise the window into features (ADR-011):

- mean, std (spread), min, max: the level and how much it varies
- slope: the trend, in units per minute; a rising temperature is a warning even at a normal level
- vibration only: RMS (energy), peak-to-peak (range) and kurtosis ("peakiness": spiky signals,
  typical of early bearing damage, have high kurtosis)

The same functions run in the training pipeline and in the live feature service, so the model
always sees features computed exactly the way it was trained on ("no train/serve skew").
Pure Python on purpose: ~60 values per metric don't need numpy.
"""

import math
from collections import deque
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

from iiot_common.reading import Metric, Quality, Reading

_BASIC = ("mean", "std", "min", "max", "slope")
_VIBRATION_EXTRA = ("rms", "p2p", "kurtosis")

FEATURE_NAMES: tuple[str, ...] = tuple(
    [f"{m.value}_{stat}" for m in Metric for stat in _BASIC]
    + [f"{Metric.VIBRATION.value}_{stat}" for stat in _VIBRATION_EXTRA]
)


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _std(values: Sequence[float], mean: float) -> float:
    return math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))


def _slope_per_minute(times_s: Sequence[float], values: Sequence[float]) -> float:
    """Least-squares line through the points; 0 if all timestamps are equal."""
    t_mean, v_mean = _mean(times_s), _mean(values)
    denom = sum((t - t_mean) ** 2 for t in times_s)
    if denom == 0:
        return 0.0
    return (
        60.0
        * sum((t - t_mean) * (v - v_mean) for t, v in zip(times_s, values, strict=True))
        / denom
    )


def _kurtosis(values: Sequence[float], mean: float, std: float) -> float:
    """Excess kurtosis: 0 for a normal distribution, higher for spiky signals."""
    if std == 0:
        return 0.0
    return sum(((v - mean) / std) ** 4 for v in values) / len(values) - 3.0


def metric_features(
    metric: Metric, times_s: Sequence[float], values: Sequence[float]
) -> dict[str, float]:
    if not values:
        raise ValueError(f"no values for {metric}")
    mean = _mean(values)
    std = _std(values, mean)
    out = {
        f"{metric.value}_mean": mean,
        f"{metric.value}_std": std,
        f"{metric.value}_min": min(values),
        f"{metric.value}_max": max(values),
        f"{metric.value}_slope": _slope_per_minute(times_s, values),
    }
    if metric is Metric.VIBRATION:
        out["vibration_rms"] = math.sqrt(_mean([v * v for v in values]))
        out["vibration_p2p"] = max(values) - min(values)
        out["vibration_kurtosis"] = _kurtosis(values, mean, std)
    return {name: round(value, 6) for name, value in out.items()}


class SlidingWindow:
    """The last `length` of good readings of one device, per metric, in event time.

    Event time = the readings' own timestamps, not the clock of this process, so delayed or
    replayed data lands in the right window.
    """

    def __init__(self, length: timedelta) -> None:
        self.length = length
        self._points: dict[Metric, deque[tuple[datetime, float]]] = {m: deque() for m in Metric}
        self.latest: datetime | None = None

    def add(self, readings: Iterable[Reading]) -> None:
        for r in readings:
            if r.quality is not Quality.GOOD:
                continue  # stale or bad values would distort the statistics
            self._points[r.metric].append((r.ts, r.value))
            if self.latest is None or r.ts > self.latest:
                self.latest = r.ts
        self._evict()

    def _evict(self) -> None:
        if self.latest is None:
            return
        cutoff = self.latest - self.length
        for points in self._points.values():
            while points and points[0][0] <= cutoff:
                points.popleft()

    def counts(self) -> dict[Metric, int]:
        return {m: len(p) for m, p in self._points.items()}

    def features(self, min_samples: int) -> tuple[dict[str, float], int] | None:
        """All features, plus the smallest sample count; None if any metric has too few samples."""
        counts = self.counts()
        if self.latest is None or min(counts.values()) < min_samples:
            return None
        start = self.latest - self.length
        out: dict[str, float] = {}
        for metric, points in self._points.items():
            times = [(ts - start).total_seconds() for ts, _ in points]
            values = [v for _, v in points]
            out.update(metric_features(metric, times, values))
        return out, min(counts.values())
