"""Modbus TCP adapter: poll each registered device and decode its registers.

Modbus has no push and no timestamps, so the adapter asks every `poll_interval_s` and stamps
each reading with the time the answer arrived. Decoding uses the registry's register map:
raw 16-bit value -> signed or unsigned integer -> multiplied by `scale`.

Devices behind the same host:port (a gateway) share one TCP connection, with a lock so only one
request is on the wire at a time, as Modbus expects. Each device is polled by its own task, so a
slow or dead device never delays the others.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Sequence
from datetime import UTC, datetime

from pymodbus.client import AsyncModbusTcpClient
from pymodbus.exceptions import ModbusException

from device_layer.registry import ModbusDevice
from iiot_common.reading import METRIC_UNITS, Quality, Reading, SourceProtocol

log = logging.getLogger("device_layer.modbus")
logging.getLogger("pymodbus").setLevel(logging.CRITICAL)  # we log failures ourselves, once

MAX_BACKOFF_S = 30.0


def decode(raw: int, register_type: str, scale: float) -> float:
    """Turn a raw 16-bit register into a physical value (two's complement for int16)."""
    value = raw - 0x10000 if register_type == "int16" and raw >= 0x8000 else raw
    return round(value * scale, 6)


def read_span(device: ModbusDevice) -> tuple[int, int]:
    """One read covering every mapped register (and the heartbeat): fewer round trips."""
    addresses = [r.address for r in device.registers]
    if device.heartbeat_address is not None:
        addresses.append(device.heartbeat_address)
    start = min(addresses)
    return start, max(addresses) - start + 1


def to_readings(
    device: ModbusDevice, registers: Sequence[int], start: int, ts: datetime, quality: Quality
) -> list[Reading]:
    return [
        Reading(
            device_id=device.device_id,
            metric=spec.metric,
            value=decode(registers[spec.address - start], spec.type, spec.scale),
            unit=METRIC_UNITS[spec.metric],
            ts=ts,
            quality=quality,
            source_protocol=SourceProtocol.MODBUS,
        )
        for spec in device.registers
    ]


class _Connection:
    """A shared client for one host:port, with a lock serialising requests."""

    def __init__(self, host: str, port: int, timeout_s: float) -> None:
        self.client = AsyncModbusTcpClient(host, port=port, timeout=timeout_s, retries=0)
        self.lock = asyncio.Lock()


class ModbusAdapter:
    name = "modbus"

    def __init__(self, devices: list[ModbusDevice]) -> None:
        self._devices = devices
        self._connections: dict[tuple[str, int], _Connection] = {}
        self._ok: dict[str, bool] = {d.device_id: False for d in devices}
        self._last_heartbeat: dict[str, int] = {}
        self._queue: asyncio.Queue[list[Reading]] = asyncio.Queue(maxsize=1000)
        self.poll_errors = 0

    @property
    def connected(self) -> bool:
        return all(self._ok.values())

    def device_status(self) -> dict[str, bool]:
        return dict(self._ok)

    def _connection(self, device: ModbusDevice) -> _Connection:
        key = (device.host, device.port)
        if key not in self._connections:
            self._connections[key] = _Connection(device.host, device.port, device.timeout_s)
        return self._connections[key]

    async def poll_once(self, device: ModbusDevice) -> list[Reading]:
        """Read one device once. Raises ModbusException or OSError on failure."""
        conn = self._connection(device)
        start, count = read_span(device)
        async with conn.lock:
            if not conn.client.connected and not await conn.client.connect():
                raise ModbusException(f"cannot connect to {device.host}:{device.port}")
            result = await conn.client.read_input_registers(
                start, count=count, device_id=device.unit_id
            )
        if result.isError():
            raise ModbusException(f"device {device.device_id} answered with error {result}")
        ts = datetime.now(UTC)
        quality = Quality.GOOD
        if device.heartbeat_address is not None:
            heartbeat = result.registers[device.heartbeat_address - start]
            if self._last_heartbeat.get(device.device_id) == heartbeat:
                quality = Quality.STALE  # the device answers but its values are frozen
            self._last_heartbeat[device.device_id] = heartbeat
        return to_readings(device, result.registers, start, ts, quality)

    async def _poll_forever(self, device: ModbusDevice) -> None:
        failures = 0
        while True:
            try:
                readings = await self.poll_once(device)
            except (ModbusException, OSError, TimeoutError) as exc:
                self.poll_errors += 1
                if self._ok[device.device_id] or failures == 0:
                    log.warning(
                        "poll failed", extra={"device_id": device.device_id, "error": str(exc)}
                    )
                self._ok[device.device_id] = False
                failures += 1
                await asyncio.sleep(min(device.poll_interval_s * 2**failures, MAX_BACKOFF_S))
                continue
            if not self._ok[device.device_id]:
                log.info("device online", extra={"device_id": device.device_id})
            self._ok[device.device_id], failures = True, 0
            if self._queue.full():
                self._queue.get_nowait()  # consumer is stuck: keep the newest data
            self._queue.put_nowait(readings)
            await asyncio.sleep(device.poll_interval_s)

    async def readings(self) -> AsyncGenerator[list[Reading]]:
        tasks = [
            asyncio.create_task(self._poll_forever(d), name=f"modbus-{d.device_id}")
            for d in self._devices
        ]
        try:
            while True:
                yield await self._queue.get()
        finally:
            for task in tasks:
                task.cancel()
            for conn in self._connections.values():
                conn.client.close()
