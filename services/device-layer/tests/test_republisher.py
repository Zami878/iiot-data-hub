from datetime import UTC, datetime

from device_layer.republisher import Republisher, batches_by_device
from iiot_common.reading import Reading


def reading(device: str, metric: str = "load") -> Reading:
    return Reading.model_validate(
        {
            "device_id": device,
            "metric": metric,
            "value": 1,
            "unit": "percent" if metric == "load" else "rpm",
            "ts": datetime(2026, 11, 29, tzinfo=UTC),
            "source_protocol": "modbus",
        }
    )


def test_readings_are_grouped_into_one_batch_per_device() -> None:
    batches = batches_by_device(
        [reading("motor-2"), reading("motor-1"), reading("motor-2", "speed")]
    )
    assert [(b.device_id, len(b.readings)) for b in batches] == [("motor-1", 1), ("motor-2", 2)]


def test_full_queue_drops_the_oldest_batch() -> None:
    publisher = Republisher("unused", 1, "u", "p", max_batches=2)
    for device in ("motor-1", "motor-2", "motor-3"):
        publisher.offer([reading(device)])
    assert publisher.dropped == 1
