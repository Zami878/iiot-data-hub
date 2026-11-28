from datetime import UTC, datetime

import pytest

from simulator.fleet import Fleet, Protocol, parse_devices
from simulator.model import Telemetry
from simulator.registers import HEARTBEAT_ADDRESS, encode, encode_telemetry


def test_parse_devices() -> None:
    assert parse_devices("motor-1:mqtt, motor-2:modbus,motor-3:opcua") == [
        ("motor-1", Protocol.MQTT),
        ("motor-2", Protocol.MODBUS),
        ("motor-3", Protocol.OPCUA),
    ]


@pytest.mark.parametrize(
    "spec",
    ["", "motor-1:http", "Motor-1:mqtt", "pump-1:mqtt", "motor-1:mqtt,motor-1:modbus", "motor-1"],
)
def test_invalid_device_specs_are_rejected(spec: str) -> None:
    with pytest.raises(ValueError):
        parse_devices(spec)


def test_tick_updates_every_device_and_counts_samples() -> None:
    fleet = Fleet("motor-1:mqtt,motor-2:modbus", seed=1)
    now = datetime(2026, 11, 29, tzinfo=UTC)
    fleet.tick(1.0, now)
    fleet.tick(1.0, now)
    for device in fleet.devices.values():
        assert device.latest is not None
        assert device.latest_ts == now
        assert device.samples == 2
    assert [d.device_id for d in fleet.by_protocol(Protocol.MODBUS)] == ["motor-2"]
    assert fleet.devices["motor-2"].number == 2


def test_encode_scales_rounds_and_uses_twos_complement() -> None:
    assert encode(52.34, 0.1, signed=True) == 523
    assert encode(-1.0, 0.1, signed=True) == 0xFFF6  # -10 in two's complement
    assert encode(1474.5, 0.1, signed=False) == 14745
    assert encode(1e9, 0.01, signed=False) == 65535  # clamped, not wrapped
    assert encode(-5.0, 0.01, signed=False) == 0


def test_register_layout() -> None:
    telemetry = Telemetry(
        temperature_c=52.3, vibration_mm_s=1.45, current_a=11.8, speed_rpm=1474.5, load_pct=65.0
    )
    assert encode_telemetry(telemetry, samples=70000) == [523, 145, 1180, 14745, 650, 70000 % 65536]
    assert HEARTBEAT_ADDRESS == 5
