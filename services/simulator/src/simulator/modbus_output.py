"""Modbus TCP output: one server, one Modbus *unit* (device ID) per Modbus motor.

This imitates a Modbus gateway on an RS-485 line: one TCP address, several devices behind it,
selected by unit ID (motor-2 is unit 2). Values are filled into the registers at the moment a
client reads them, so a poll always sees the latest sample (see registers.py for the layout).
Clients may only read: any write request is refused with the Modbus error ILLEGAL_FUNCTION.
"""

import logging

from pymodbus.constants import ExcCodes
from pymodbus.server import ModbusTcpServer
from pymodbus.simulator import DataType, SimData, SimDevice

from simulator.fleet import Device, Fleet, Protocol
from simulator.registers import REGISTER_COUNT, encode_telemetry

log = logging.getLogger("simulator.modbus")
logging.getLogger("pymodbus").setLevel(logging.WARNING)  # pymodbus logs every request at INFO


def _make_action(device: Device):  # type: ignore[no-untyped-def]  # signature defined by pymodbus
    async def on_request(
        func_code: int,
        start_address: int,
        address: int,
        count: int,
        registers: list[int],
        values: list[int] | list[bool] | None,
    ) -> ExcCodes | None:
        if values is not None:
            return ExcCodes.ILLEGAL_FUNCTION  # read-only device
        if device.latest is not None:
            registers[0:REGISTER_COUNT] = encode_telemetry(device.latest, device.samples)
        return None

    return on_request


class ModbusOutput:
    def __init__(self, fleet: Fleet, host: str, port: int) -> None:
        self._devices = fleet.by_protocol(Protocol.MODBUS)
        self._address = (host, port)
        self._server: ModbusTcpServer | None = None

    @property
    def listening(self) -> bool:
        return self._server is not None and self._server.is_active()

    async def run(self) -> None:
        if not self._devices:
            return
        sim_devices = [
            SimDevice(
                id=device.number,
                simdata=[
                    SimData(address=0, count=REGISTER_COUNT, values=0, datatype=DataType.REGISTERS)
                ],
                action=_make_action(device),
            )
            for device in self._devices
        ]
        self._server = ModbusTcpServer(sim_devices, address=self._address)
        log.info(
            "modbus server listening",
            extra={"port": self._address[1], "units": [d.number for d in self._devices]},
        )
        await self._server.serve_forever()

    async def stop(self) -> None:
        if self._server is not None:
            await self._server.shutdown()  # type: ignore[no-untyped-call]  # untyped in pymodbus
