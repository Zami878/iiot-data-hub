"""Turns a stream of reading batches into feature vectors, one per device every `hop`.

Event-time driven: a device's window closes when *its own readings* have advanced by `hop` since
the last emitted window, not when this process's clock says so. The same input therefore always
produces the same features, which keeps tests deterministic and replays correct.
"""

from datetime import datetime, timedelta

from iiot_common.features import SlidingWindow
from iiot_common.messages import FeatureVector, ReadingBatch


class FeatureEngine:
    def __init__(self, window: timedelta, hop: timedelta, min_samples: int) -> None:
        self.window, self.hop, self.min_samples = window, hop, min_samples
        self._windows: dict[str, SlidingWindow] = {}
        self._last_emit: dict[str, datetime] = {}

    def add(self, batch: ReadingBatch) -> FeatureVector | None:
        """Add one batch; return a feature vector if this device's next window is due."""
        window = self._windows.setdefault(batch.device_id, SlidingWindow(self.window))
        window.add(batch.readings)
        end = window.latest
        if end is None:
            return None
        last = self._last_emit.get(batch.device_id)
        if last is not None and end - last < self.hop:
            return None
        result = window.features(self.min_samples)
        if result is None:
            return None  # not enough data yet (e.g. just started, or device was offline)
        features, n_samples = result
        self._last_emit[batch.device_id] = end
        return FeatureVector(
            device_id=batch.device_id,
            window_start=end - self.window,
            window_end=end,
            n_samples=n_samples,
            features=features,
        )

    def devices(self) -> list[str]:
        return sorted(self._windows)
