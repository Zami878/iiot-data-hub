"""Turns a stream of reading batches into feature vectors, one per device every `hop`.

Event-time driven: a device's window closes when *its own readings* have advanced by `hop` since
the last emitted window, not when this process's clock says so. The same input therefore always
produces the same features, which keeps tests deterministic and replays correct.

Clock jumps: if a device's readings suddenly come from more than one window *before* its newest
reading, its clock was reset (a reboot that set the hardware clock to local time, an NTP
correction). Waiting for event time to catch up could take hours, so the device starts over as
if it were new: one window of warm-up instead of hours without features.
"""

import logging
from datetime import datetime, timedelta

from iiot_common.features import SlidingWindow
from iiot_common.messages import FeatureVector, ReadingBatch

log = logging.getLogger("feature_service.engine")


class FeatureEngine:
    def __init__(self, window: timedelta, hop: timedelta, min_samples: int) -> None:
        self.window, self.hop, self.min_samples = window, hop, min_samples
        self._windows: dict[str, SlidingWindow] = {}
        self._last_emit: dict[str, datetime] = {}
        self.clock_resets = 0

    def _clock_went_back(self, batch: ReadingBatch) -> bool:
        window = self._windows.get(batch.device_id)
        if window is None or window.latest is None or not batch.readings:
            return False
        newest = max(r.ts for r in batch.readings)
        return newest < window.latest - self.window

    def add(self, batch: ReadingBatch) -> FeatureVector | None:
        """Add one batch; return a feature vector if this device's next window is due."""
        if self._clock_went_back(batch):
            log.warning(
                "device clock went back; restarting its window",
                extra={"device_id": batch.device_id},
            )
            self.clock_resets += 1
            del self._windows[batch.device_id]
            self._last_emit.pop(batch.device_id, None)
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
