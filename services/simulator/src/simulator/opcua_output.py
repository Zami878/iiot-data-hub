"""OPC UA output: a server with one object per OPC UA motor and one variable per sensor.

Address space (what a client sees when it browses):

    Objects/
      Motors/
        motor-3/
          Temperature   Double, node id  ns=<idx>;s=motor-3.temperature   (unit in Description)
          Vibration     ...
          Current, Speed, Load

`<idx>` is the namespace index of URI `urn:iiot-data-hub:simulator`. Indexes can change between
servers, so clients look the index up by URI rather than hard-coding it.

Each value is written with a **source timestamp** (when it was measured), one of the things
OPC UA adds over Modbus. Security mode is None in the prototype (ADR-009), and the server is only
reachable inside the Compose network.
"""

import logging
from typing import cast

from asyncua import ua
from asyncua.common.node import Node
from asyncua.server.server import Server

from simulator.fleet import Fleet, Protocol

log = logging.getLogger("simulator.opcua")
for noisy in ("asyncua", "asyncua.server", "asyncua.common"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

NAMESPACE_URI = "urn:iiot-data-hub:simulator"

# (variable name, Telemetry field, canonical metric, unit) for each sensor.
VARIABLES = (
    ("Temperature", "temperature_c", "temperature", "degC"),
    ("Vibration", "vibration_mm_s", "vibration", "mm/s"),
    ("Current", "current_a", "current", "A"),
    ("Speed", "speed_rpm", "speed", "rpm"),
    ("Load", "load_pct", "load", "percent"),
)


def node_id_string(device_id: str, metric: str) -> str:
    return f"{device_id}.{metric}"


class OpcUaOutput:
    def __init__(self, fleet: Fleet, host: str, port: int) -> None:
        self._devices = fleet.by_protocol(Protocol.OPCUA)
        self._endpoint = f"opc.tcp://{host}:{port}/iiot/"
        self._server: Server | None = None
        self._nodes: dict[tuple[str, str], Node] = {}  # (device_id, Telemetry field) -> node
        self.running = False

    async def start(self) -> None:
        if not self._devices:
            return
        server = Server()
        await server.init()
        server.set_endpoint(self._endpoint)
        server.set_server_name("IIoT Data Hub motor simulator")
        server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        idx = await server.register_namespace(NAMESPACE_URI)
        motors = await server.nodes.objects.add_folder(idx, "Motors")
        for device in self._devices:
            obj = await motors.add_object(idx, device.device_id)
            for name, field, metric, unit in VARIABLES:
                node = await obj.add_variable(
                    ua.NodeId(ua.String(node_id_string(device.device_id, metric)), ua.Int16(idx)),
                    name,
                    0.0,
                    ua.VariantType.Double,
                )
                await node.write_attribute(
                    ua.attribute_ids.AttributeIds.Description,
                    ua.DataValue(ua.Variant(ua.LocalizedText(f"{name} in {unit}"))),
                )
                self._nodes[(device.device_id, field)] = node
        await server.start()
        self._server, self.running = server, True
        log.info("opcua server listening", extra={"endpoint": self._endpoint})

    async def publish(self) -> None:
        """Write every OPC UA motor's latest sample into its variables."""
        for device in self._devices:
            if device.latest is None or device.latest_ts is None:
                continue
            for _, field, _, _ in VARIABLES:
                value = ua.DataValue(
                    ua.Variant(float(getattr(device.latest, field)), ua.VariantType.Double),
                    SourceTimestamp=cast(ua.DateTime, device.latest_ts),  # typing only
                    ServerTimestamp=cast(ua.DateTime, device.latest_ts),
                )
                await self._nodes[(device.device_id, field)].write_value(value)

    async def stop(self) -> None:
        if self._server is not None:
            await self._server.stop()
            self.running = False
