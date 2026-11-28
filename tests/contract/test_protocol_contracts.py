"""Contract tests: the simulator (producer) and the Device Layer (consumer) must agree.

Each protocol is tested end to end in-process with the real libraries: the simulator's real
Modbus/OPC UA servers and MQTT payload builder against the Device Layer's real adapters and the
registry file that is actually deployed. If either side changes alone, these tests fail.
"""

import asyncio
import contextlib
import socket
from datetime import UTC, datetime
from pathlib import Path

import pytest

from device_layer.adapters.modbus import ModbusAdapter
from device_layer.adapters.mqtt import normalize
from device_layer.adapters.opcua import OpcUaAdapter
from iiot_common.reading import Metric, Quality, Reading
from iiot_common.registry import ModbusDevice, OpcUaDevice, load_registry
from simulator.config import Settings as SimSettings
from simulator.fleet import Fleet, parse_devices
from simulator.modbus_output import ModbusOutput
from simulator.opcua_output import NAMESPACE_URI, VARIABLES, OpcUaOutput, node_id_string
from simulator.payload import build_payload, topic_for
from simulator.registers import HEARTBEAT_ADDRESS, REGISTER_MAP

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = load_registry(ROOT / "deploy/compose/registry/devices.yaml")
FIELD_TO_METRIC = {field: Metric(metric) for _, field, metric, _ in VARIABLES}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def expected_values(fleet: Fleet, device_id: str) -> dict[Metric, float]:
    telemetry = fleet.devices[device_id].latest
    assert telemetry is not None
    return {metric: getattr(telemetry, field) for field, metric in FIELD_TO_METRIC.items()}


# --- configuration contracts ---------------------------------------------------------------


def test_deployed_modbus_map_matches_simulator_firmware() -> None:
    (device,) = REGISTRY.modbus()
    deployed = {r.metric: (r.address, r.type == "int16", r.scale) for r in device.registers}
    firmware = {FIELD_TO_METRIC[r.field]: (r.address, r.signed, r.scale) for r in REGISTER_MAP}
    assert deployed == firmware
    assert device.heartbeat_address == HEARTBEAT_ADDRESS
    assert device.port == SimSettings.model_fields["modbus_port"].default
    assert device.unit_id == int(device.device_id.removeprefix("motor-"))


def test_deployed_opcua_nodes_match_simulator_address_space() -> None:
    (device,) = REGISTRY.opcua()
    assert device.namespace_uri == NAMESPACE_URI
    assert device.endpoint.endswith(f":{SimSettings.model_fields['opcua_port'].default}/iiot/")
    assert {n.metric: n.node for n in device.nodes} == {
        metric: node_id_string(device.device_id, metric.value)
        for metric in FIELD_TO_METRIC.values()
    }


def test_registry_lists_every_simulated_motor_with_its_protocol() -> None:
    default = SimSettings.model_fields["devices"].default
    simulated = {device_id: protocol.value for device_id, protocol in parse_devices(default)}
    assert {d.device_id: d.protocol for d in REGISTRY.devices} == simulated


# --- wire contracts ------------------------------------------------------------------------


def test_mqtt_payload_round_trip() -> None:
    fleet = Fleet("motor-1:mqtt", seed=1)
    ts = fleet.tick(1.0, datetime(2026, 11, 29, tzinfo=UTC))
    device = fleet.devices["motor-1"]
    assert device.latest is not None
    readings = normalize(topic_for("motor-1"), build_payload("motor-1", ts, device.latest))
    assert {r.metric: r.value for r in readings} == expected_values(fleet, "motor-1")
    assert all(r.ts == ts for r in readings)


async def test_modbus_round_trip_with_heartbeat() -> None:
    fleet = Fleet("motor-2:modbus", seed=2)
    fleet.tick(1.0)
    port = free_port()
    server = ModbusOutput(fleet, "127.0.0.1", port)
    server_task = asyncio.create_task(server.run())
    (deployed,) = REGISTRY.modbus()
    device = ModbusDevice.model_validate(
        deployed.model_dump() | {"host": "127.0.0.1", "port": port}
    )
    adapter = ModbusAdapter([device])
    try:
        readings: list[Reading] = []
        for _ in range(50):  # wait for the server socket
            with contextlib.suppress(Exception):
                readings = await adapter.poll_once(device)
                break
            await asyncio.sleep(0.1)
        assert readings, "could not poll the simulator's Modbus server"
        got = {r.metric: r.value for r in readings}
        for metric, value in expected_values(fleet, "motor-2").items():
            scale = next(r.scale for r in device.registers if r.metric == metric)
            assert got[metric] == pytest.approx(value, abs=scale / 2 + 1e-9), metric
        assert all(r.quality is Quality.GOOD for r in readings)

        frozen = await adapter.poll_once(device)  # no tick: heartbeat unchanged
        assert all(r.quality is Quality.STALE for r in frozen)
        fleet.tick(1.0)
        assert all(r.quality is Quality.GOOD for r in await adapter.poll_once(device))
    finally:
        await server.stop()
        server_task.cancel()


async def test_opcua_subscription_round_trip() -> None:
    fleet = Fleet("motor-3:opcua", seed=3)
    measured_at = fleet.tick(1.0, datetime(2026, 11, 29, 10, 0, tzinfo=UTC))
    port = free_port()
    server = OpcUaOutput(fleet, "127.0.0.1", port)
    await server.start()
    (deployed,) = REGISTRY.opcua()
    device = OpcUaDevice.model_validate(
        deployed.model_dump()
        | {"endpoint": f"opc.tcp://127.0.0.1:{port}/iiot/", "sampling_interval_ms": 100}
    )
    adapter = OpcUaAdapter([device])
    stream = adapter.readings()
    try:
        await server.publish()
        received: dict[Metric, Reading] = {}
        async with asyncio.timeout(15):
            while len(received) < len(Metric):
                for reading in await anext(stream):
                    received[reading.metric] = reading
        assert {m: r.value for m, r in received.items()} == expected_values(fleet, "motor-3")
        assert all(r.ts == measured_at for r in received.values())  # the device's timestamp
        assert adapter.connected
    finally:
        await stream.aclose()
        await server.stop()
