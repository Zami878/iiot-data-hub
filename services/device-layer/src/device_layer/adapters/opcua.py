"""OPC UA adapter: subscribe to each device's nodes and receive changes as they happen.

How an OPC UA subscription works: the client creates a *subscription* (with a publishing interval)
and adds *monitored items* (the nodes). The server samples them and pushes every change with its
**source timestamp** (when it was measured) and a **status code** (good/uncertain/bad). So unlike
Modbus, we neither poll nor invent timestamps.

Namespace indexes are looked up by URI on every connect, because a server may number them
differently after a restart. Connection loss is detected by a periodic check and followed by a
reconnect with backoff; subscriptions are recreated on reconnect.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any

from asyncua import ua
from asyncua.client.client import Client
from asyncua.common.node import Node

from device_layer.registry import OpcUaDevice
from iiot_common.reading import METRIC_UNITS, Metric, Quality, Reading, SourceProtocol

log = logging.getLogger("device_layer.opcua")
for noisy in ("asyncua", "asyncua.client", "asyncua.common"):
    logging.getLogger(noisy).setLevel(logging.ERROR)

MAX_BACKOFF_S = 30.0
CHECK_INTERVAL_S = 2.0


def quality_from_status(status: ua.StatusCode | None) -> Quality:
    if status is None or status.is_good():
        return Quality.GOOD
    return Quality.BAD


class _ChangeHandler:
    """asyncua calls `datachange_notification` for every pushed value."""

    def __init__(
        self, nodes: dict[str, tuple[str, Metric]], queue: asyncio.Queue[list[Reading]]
    ) -> None:
        self._nodes = nodes  # node id string -> (device_id, metric)
        self._queue = queue

    def datachange_notification(self, node: Node, val: Any, data: Any) -> None:
        target = self._nodes.get(node.nodeid.to_string())
        if target is None:
            return
        device_id, metric = target
        data_value: ua.DataValue = data.monitored_item.Value
        ts = data_value.SourceTimestamp or data_value.ServerTimestamp or datetime.now(UTC)
        try:
            reading = Reading(
                device_id=device_id,
                metric=metric,
                value=float(val),
                unit=METRIC_UNITS[metric],
                ts=ts if ts.tzinfo else ts.replace(tzinfo=UTC),  # OPC UA timestamps are UTC
                quality=quality_from_status(data_value.StatusCode),
                source_protocol=SourceProtocol.OPCUA,
            )
        except (ValueError, TypeError) as exc:
            log.warning(
                "rejected value",
                extra={"device_id": device_id, "metric": metric, "error": str(exc)},
            )
            return
        if self._queue.full():
            self._queue.get_nowait()
        self._queue.put_nowait([reading])


class OpcUaAdapter:
    name = "opcua"

    def __init__(self, devices: list[OpcUaDevice]) -> None:
        self._devices = devices
        self._ok: dict[str, bool] = {d.device_id: False for d in devices}
        self._queue: asyncio.Queue[list[Reading]] = asyncio.Queue(maxsize=5000)

    @property
    def connected(self) -> bool:
        return all(self._ok.values())

    def device_status(self) -> dict[str, bool]:
        return dict(self._ok)

    async def _serve_device(self, device: OpcUaDevice) -> None:
        failures = 0
        while True:
            client = Client(device.endpoint, timeout=5)
            try:
                await client.connect()
                idx = await client.get_namespace_index(device.namespace_uri)
                nodes: dict[str, tuple[str, Metric]] = {}
                watched: list[Node] = []
                for spec in device.nodes:
                    node = client.get_node(ua.NodeId(ua.String(spec.node), ua.Int16(idx)))
                    nodes[node.nodeid.to_string()] = (device.device_id, spec.metric)
                    watched.append(node)
                subscription = await client.create_subscription(
                    device.sampling_interval_ms, _ChangeHandler(nodes, self._queue)
                )
                await subscription.subscribe_data_change(watched)
                self._ok[device.device_id], failures = True, 0
                log.info("subscribed", extra={"device_id": device.device_id, "nodes": len(watched)})
                while True:  # detect a lost connection; asyncua doesn't reconnect by itself
                    await asyncio.sleep(CHECK_INTERVAL_S)
                    await client.check_connection()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self._ok[device.device_id] or failures == 0:
                    log.warning(
                        "opcua connection failed",
                        extra={"device_id": device.device_id, "error": repr(exc)},
                    )
                self._ok[device.device_id] = False
                failures += 1
            finally:
                try:
                    await asyncio.wait_for(client.disconnect(), timeout=2)
                except Exception:  # noqa: S110 - already broken; nothing more to do
                    pass
            await asyncio.sleep(min(2**failures, MAX_BACKOFF_S))

    async def readings(self) -> AsyncGenerator[list[Reading]]:
        tasks = [
            asyncio.create_task(self._serve_device(d), name=f"opcua-{d.device_id}")
            for d in self._devices
        ]
        try:
            while True:
                yield await self._queue.get()
        finally:
            for task in tasks:
                task.cancel()
