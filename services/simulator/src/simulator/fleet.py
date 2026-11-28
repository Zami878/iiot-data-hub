"""The simulated plant: a set of motors, each exposed over one protocol.

`SIM_DEVICES=motor-1:mqtt,motor-2:modbus,motor-3:opcua` means motor-1 publishes MQTT, motor-2
is a Modbus TCP device and motor-3 an OPC UA device. A real plant mixes protocols in the same
way, which is exactly what the Device Layer has to cope with.

The fleet steps every motor once per tick and keeps the latest sample of each; the protocol
outputs (mqtt_output, modbus_output, opcua_output) read those samples.
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from iiot_common.reading import ID_PATTERN
from simulator.model import MotorModel, Telemetry, build_motor


class Protocol(StrEnum):
    MQTT = "mqtt"
    MODBUS = "modbus"
    OPCUA = "opcua"


@dataclass
class Device:
    device_id: str
    protocol: Protocol
    number: int  # motor-2 -> 2; also its Modbus unit ID
    model: MotorModel
    latest: Telemetry | None = None
    latest_ts: datetime | None = None
    samples: int = field(default=0)  # increments every tick; exposed as a Modbus heartbeat


def parse_devices(spec: str) -> list[tuple[str, Protocol]]:
    """Parse 'motor-1:mqtt,motor-2:modbus' into [(id, protocol), ...], rejecting bad input."""
    devices: list[tuple[str, Protocol]] = []
    for item in filter(None, (part.strip() for part in spec.split(","))):
        device_id, _, proto = item.partition(":")
        if not re.fullmatch(ID_PATTERN, device_id):
            raise ValueError(f"invalid device id {device_id!r}")
        if not re.fullmatch(r"motor-\d{1,3}", device_id):
            raise ValueError(f"device id must look like motor-<n>, got {device_id!r}")
        devices.append((device_id, Protocol(proto)))
    if len({d for d, _ in devices}) != len(devices):
        raise ValueError("duplicate device ids")
    if not devices:
        raise ValueError("no devices configured")
    return devices


class Fleet:
    def __init__(self, spec: str, seed: int) -> None:
        self.devices: dict[str, Device] = {}
        for device_id, protocol in parse_devices(spec):
            number = int(device_id.removeprefix("motor-"))
            self.devices[device_id] = Device(device_id, protocol, number, build_motor(number, seed))

    def by_protocol(self, protocol: Protocol) -> list[Device]:
        return [d for d in self.devices.values() if d.protocol is protocol]

    def tick(self, dt: float, now: datetime | None = None) -> datetime:
        ts = now or datetime.now(UTC)
        for device in self.devices.values():
            device.latest = device.model.step(dt)
            device.latest_ts = ts
            device.samples += 1
        return ts
