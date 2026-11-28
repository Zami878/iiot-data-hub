from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from iiot_common.reading import Reading
from iiot_common.storage import StorageError
from iiot_common.writer import BufferedWriter


def readings(n: int, start: int = 0) -> list[Reading]:
    t0 = datetime(2026, 11, 29, tzinfo=UTC)
    return [
        Reading.model_validate(
            {
                "device_id": "motor-1",
                "metric": "load",
                "value": float(i),
                "unit": "percent",
                "ts": t0 + timedelta(seconds=i),
                "source_protocol": "mqtt",
            }
        )
        for i in range(start, start + n)
    ]


class FakeStore:
    def __init__(self) -> None:
        self.up = True
        self.rows: list[Reading] = []

    async def write_readings(self, batch: Iterable[Reading]) -> int:
        if not self.up:
            raise StorageError("database down")
        items = list(batch)
        self.rows.extend(items)
        return len(items)


async def test_flush_writes_everything_in_order() -> None:
    store = FakeStore()
    writer = BufferedWriter(store.write_readings, max_items=100)
    writer.add(readings(10))
    await writer.flush()
    assert [r.value for r in store.rows] == [float(i) for i in range(10)]
    assert writer.pending == 0
    assert writer.written == 10


async def test_outage_keeps_readings_and_recovers_without_loss_or_duplicates() -> None:
    store = FakeStore()
    writer = BufferedWriter(store.write_readings, max_items=100)
    store.up = False
    writer.add(readings(5))
    await writer.flush()
    assert writer.pending == 5
    assert not writer.last_write_ok
    writer.add(readings(5, start=5))
    store.up = True
    await writer.flush()
    assert [r.value for r in store.rows] == [float(i) for i in range(10)]
    assert writer.pending == 0
    assert writer.last_write_ok


async def test_full_buffer_drops_oldest_and_counts_them() -> None:
    store = FakeStore()
    store.up = False
    writer = BufferedWriter(store.write_readings, max_items=5)
    writer.add(readings(8))
    assert writer.pending == 5
    assert writer.dropped == 3
    store.up = True
    await writer.flush()
    assert [r.value for r in store.rows] == [3.0, 4.0, 5.0, 6.0, 7.0]  # the newest five survive
