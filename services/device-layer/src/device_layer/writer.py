"""Buffered writer: hold readings in memory and write them in batches, retrying on failure.

Why buffer? If InfluxDB restarts, readings keep arriving. Instead of losing them, we keep them
in a **bounded** queue and retry. Bounded means a maximum size: if the outage lasts so long that
the queue fills, the *oldest* readings are dropped (and counted), so memory can never grow
without limit and crash the edge node. That trade-off is called backpressure handling.
"""

import logging
from collections import deque
from collections.abc import Iterable
from typing import Protocol

from iiot_common.reading import Reading
from iiot_common.storage import StorageError

log = logging.getLogger("device_layer.writer")

BATCH_SIZE = 5_000


class ReadingStore(Protocol):
    async def write_readings(self, readings: Iterable[Reading]) -> int: ...


class BufferedWriter:
    def __init__(self, store: ReadingStore, max_readings: int) -> None:
        self._store = store
        self._buffer: deque[Reading] = deque(maxlen=max_readings)
        self.written = 0
        self.dropped = 0
        self.last_write_ok = True

    @property
    def pending(self) -> int:
        return len(self._buffer)

    def add(self, readings: Iterable[Reading]) -> None:
        for reading in readings:
            if len(self._buffer) == self._buffer.maxlen:
                self.dropped += 1  # deque(maxlen) silently drops the oldest; we count it
            self._buffer.append(reading)

    async def flush(self) -> None:
        """Write everything buffered, oldest first. On failure, keep it for the next flush.

        The batch is taken out of the buffer *before* the (slow) write, so readings arriving
        meanwhile can't shift it. If the write fails, the batch goes back to the front.
        """
        while self._buffer:
            batch = [self._buffer.popleft() for _ in range(min(BATCH_SIZE, len(self._buffer)))]
            try:
                await self._store.write_readings(batch)
            except StorageError as exc:
                maxlen = self._buffer.maxlen or 0
                overflow = max(0, len(self._buffer) + len(batch) - maxlen)
                self.dropped += overflow  # extendleft on a full deque drops the newest items
                self._buffer.extendleft(reversed(batch))
                if self.last_write_ok:
                    log.warning(
                        "write failed, buffering",
                        extra={"error": str(exc), "pending": self.pending},
                    )
                self.last_write_ok = False
                return
            self.written += len(batch)
            if not self.last_write_ok:
                log.info("writes recovered", extra={"pending": self.pending})
            self.last_write_ok = True
