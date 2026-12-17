"""Turns a stream of reading batches into feature vectors, one per device every `hop`.

Event-time driven: a device's window closes when *its own readings* have advanced by `hop` since
the last emitted window, not when this process's clock says so. The same input therefore always
produces the same features, which keeps tests deterministic and replays correct.

Clock jumps: a batch whose newest reading is more than one window *before* the device's newest
is "behind". One such batch is late data (a redelivered message, a delayed flush): it is dropped
and counted, and the live window is kept. CLOCK_JUMP_BATCHES of them in a row mean the device's
clock really went back (a reboot that set the hardware clock to local time, an NTP correction).
Waiting for event time to catch up could take hours, so the device then starts over as if it
were new: one window of warm-up instead of hours without features.
"""

import logging
from datetime import datetime, timedelta

from iiot_common.features import SlidingWindow
from iiot_common.messages import FeatureVector, ReadingBatch

log = logging.getLogger("feature_service.engine")
CLOCK_JUMP_BATCHES = 3  # consecutive batches behind before we call it a clock jump


class FeatureEngine:
    def __init__(self, window: timedelta, hop: timedelta, min_samples: int) -> None:
        self.window, self.hop, self.min_samples = window, hop, min_samples
        self._windows: dict[str, SlidingWindow] = {}
        self._last_emit: dict[str, datetime] = {}
        self._behind: dict[str, int] = {}  # consecutive "behind" batches per device
        self.clock_resets = 0
        self.dropped_late = 0

    def _is_behind(self, batch: ReadingBatch) -> bool:
        window = self._windows.get(batch.device_id)
        if window is None or window.latest is None or not batch.readings:
            return False
        newest = max(r.ts for r in batch.readings)
        return newest < window.latest - self.window

    def add(self, batch: ReadingBatch) -> FeatureVector | None:
        """Add one batch; return a feature vector if this device's next window is due."""
        device = batch.device_id
        if not self._is_behind(batch):
            self._behind[device] = 0
        elif (behind := self._behind.get(device, 0) + 1) < CLOCK_JUMP_BATCHES:
            self._behind[device] = behind
            self.dropped_late += 1
            return None  # late data: keep the live window untouched
        else:
            log.warning(
                "device clock went back; restarting its window", extra={"device_id": device}
            )
            self.clock_resets += 1
            self._behind[device] = 0
            del self._windows[device]
            self._last_emit.pop(device, None)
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
