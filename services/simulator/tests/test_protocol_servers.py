"""Start the real Modbus and OPC UA servers in-process and read them with real clients."""

import asyncio
import socket
from datetime import UTC, datetime

from asyncua import ua
from asyncua.client.client import Client
from pymodbus.client import AsyncModbusTcpClient

from simulator.fleet import Fleet
from simulator.modbus_output import ModbusOutput
from simulator.opcua_output import NAMESPACE_URI, OpcUaOutput
from simulator.registers import encode_telemetry


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


async def test_modbus_server_serves_latest_sample_and_refuses_writes() -> None:

    fleet = Fleet("motor-2:modbus", seed=3)
    fleet.tick(1.0)
    port = free_port()
    output = ModbusOutput(fleet, "127.0.0.1", port)
    server_task = asyncio.create_task(output.run())
    client = AsyncModbusTcpClient("127.0.0.1", port=port, retries=0)
    try:
        for _ in range(50):  # wait until the server accepts connections
            if await client.connect():
                break
            await asyncio.sleep(0.1)
        device = fleet.devices["motor-2"]
        assert device.latest is not None
        result = await client.read_input_registers(0, count=6, device_id=2)
        assert not result.isError()
        assert result.registers == encode_telemetry(device.latest, device.samples)

        fleet.tick(1.0)  # the next poll sees the next sample
        result = await client.read_input_registers(5, count=1, device_id=2)
        assert result.registers == [2]  # heartbeat counter

        assert (await client.write_register(0, 1, device_id=2)).isError()
        assert (await client.read_input_registers(0, count=1, device_id=9)).isError()  # no unit 9
    finally:
        client.close()
        await output.stop()
        server_task.cancel()


async def test_opcua_server_exposes_values_with_source_timestamps() -> None:
    fleet = Fleet("motor-3:opcua", seed=4)
    measured_at = datetime(2026, 11, 29, 10, 0, 0, tzinfo=UTC)
    fleet.tick(1.0, measured_at)
    port = free_port()
    output = OpcUaOutput(fleet, "127.0.0.1", port)
    await output.start()
    try:
        await output.publish()
        async with Client(f"opc.tcp://127.0.0.1:{port}/iiot/") as client:
            idx = await client.get_namespace_index(NAMESPACE_URI)
            node = client.get_node(ua.NodeId(ua.String("motor-3.temperature"), ua.Int16(idx)))
            data_value = await node.read_data_value()
            device = fleet.devices["motor-3"]
            assert device.latest is not None
            assert data_value.Value is not None
            assert data_value.Value.Value == device.latest.temperature_c
            assert data_value.SourceTimestamp is not None
            assert data_value.SourceTimestamp.replace(tzinfo=UTC) == measured_at
            name = await node.read_browse_name()
            assert name.Name == "Temperature"
    finally:
        await output.stop()
