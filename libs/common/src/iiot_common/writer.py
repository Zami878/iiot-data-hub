"""Buffered writer: hold readings in memory and write them in batches, retrying on failure.

Why buffer? If InfluxDB restarts, readings keep arriving. Instead of losing them, we keep them
in a **bounded** queue and retry. Bounded means a maximum size: if the outage lasts so long that
the queue fills, the *oldest* readings are dropped (and counted), so memory can never grow
without limit and crash the edge node. That trade-off is called backpressure handling.
"""

import logging
from collections import deque
from collections.abc import Awaitable, Callable, Iterable

from iiot_common.storage import StorageError

log = logging.getLogger("iiot_common.writer")

BATCH_SIZE = 5_000


class BufferedWriter[T]:
    """Buffer items of type T (readings, feature vectors, predictions) and write them in batches.

    `write` is the function that stores one batch, e.g. `store.write_readings`; it must raise
    StorageError on failure so the batch is kept for the next attempt.
    """

    def __init__(self, write: Callable[[list[T]], Awaitable[int]], max_items: int) -> None:
        self._write = write
        self._buffer: deque[T] = deque(maxlen=max_items)
        self.written = 0
        self.dropped = 0
        self.last_write_ok = True

    @property
    def pending(self) -> int:
        return len(self._buffer)

    def add(self, items: Iterable[T]) -> None:
        for item in items:
            if len(self._buffer) == self._buffer.maxlen:
                self.dropped += 1  # deque(maxlen) silently drops the oldest; we count it
            self._buffer.append(item)

    async def flush(self) -> None:
        """Write everything buffered, oldest first. On failure, keep it for the next flush.

        The batch is taken out of the buffer *before* the (slow) write, so readings arriving
        meanwhile can't shift it. If the write fails, the batch goes back to the front.
        """
        while self._buffer:
            batch = [self._buffer.popleft() for _ in range(min(BATCH_SIZE, len(self._buffer)))]
            try:
                await self._write(batch)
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
