from datetime import UTC, datetime

from device_layer.adapters.modbus import decode, read_span, to_readings
from device_layer.registry import ModbusDevice
from iiot_common.reading import Quality, SourceProtocol


def test_decode_handles_scale_and_sign() -> None:
    assert decode(523, "int16", 0.1) == 52.3
    assert decode(0xFFF6, "int16", 0.1) == -1.0  # two's complement
    assert decode(0xFFF6, "uint16", 1) == 65526
    assert decode(14745, "uint16", 0.1) == 1474.5


def device(heartbeat: int | None = 5) -> ModbusDevice:
    return ModbusDevice.model_validate(
        {
            "device_id": "motor-2",
            "protocol": "modbus",
            "host": "sim",
            "unit_id": 2,
            "heartbeat_address": heartbeat,
            "registers": [
                {"metric": "temperature", "address": 0, "type": "int16", "scale": 0.1},
                {"metric": "load", "address": 4, "type": "uint16", "scale": 0.1},
            ],
        }
    )


def test_read_span_covers_registers_and_heartbeat() -> None:
    assert read_span(device()) == (0, 6)
    assert read_span(device(heartbeat=None)) == (0, 5)


def test_to_readings_builds_canonical_readings() -> None:
    ts = datetime(2026, 11, 29, tzinfo=UTC)
    readings = to_readings(device(), [523, 0, 0, 0, 650, 7], 0, ts, Quality.GOOD)
    assert [(r.metric.value, r.value, r.unit) for r in readings] == [
        ("temperature", 52.3, "degC"),
        ("load", 65.0, "percent"),
    ]
    assert all(r.source_protocol is SourceProtocol.MODBUS and r.ts == ts for r in readings)
