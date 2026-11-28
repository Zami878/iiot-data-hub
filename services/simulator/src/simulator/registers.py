"""The Modbus register map of a simulated motor (its "firmware" layout).

Modbus registers hold 16-bit integers only, so each value is multiplied by 1/scale and rounded:
52.34 degC with scale 0.1 is sent as 523. Signed values use two's complement (-1 -> 0xFFFF).
The Device Layer's device registry must describe the same map to decode it.

| Address | Value       | Type   | Scale | Example        |
|---------|-------------|--------|-------|----------------|
| 0       | temperature | int16  | 0.1   | 523 = 52.3 degC |
| 1       | vibration   | uint16 | 0.01  | 145 = 1.45 mm/s |
| 2       | current     | uint16 | 0.01  | 1180 = 11.8 A  |
| 3       | speed       | uint16 | 0.1   | 14745 = 1474.5 rpm |
| 4       | load        | uint16 | 0.1   | 650 = 65.0 %   |
| 5       | heartbeat   | uint16 | 1     | sample counter, wraps at 65535 |
"""

from dataclasses import dataclass

from simulator.model import Telemetry


@dataclass(frozen=True)
class Register:
    field: str
    address: int
    scale: float
    signed: bool


REGISTER_MAP = (
    Register("temperature_c", 0, 0.1, signed=True),
    Register("vibration_mm_s", 1, 0.01, signed=False),
    Register("current_a", 2, 0.01, signed=False),
    Register("speed_rpm", 3, 0.1, signed=False),
    Register("load_pct", 4, 0.1, signed=False),
)
HEARTBEAT_ADDRESS = 5
REGISTER_COUNT = 6


def encode(value: float, scale: float, signed: bool) -> int:
    """Scale to an integer, clamp to the 16-bit range, and return the raw register value."""
    raw = round(value / scale)
    low, high = (-32768, 32767) if signed else (0, 65535)
    raw = min(max(raw, low), high)
    return raw & 0xFFFF  # two's complement for negative numbers


def encode_telemetry(telemetry: Telemetry, samples: int) -> list[int]:
    registers = [0] * REGISTER_COUNT
    for reg in REGISTER_MAP:
        registers[reg.address] = encode(getattr(telemetry, reg.field), reg.scale, reg.signed)
    registers[HEARTBEAT_ADDRESS] = samples & 0xFFFF
    return registers
