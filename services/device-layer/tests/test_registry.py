from pathlib import Path

import pytest
from pydantic import ValidationError

from iiot_common.registry import ModbusDevice, OpcUaDevice, Registry, load_registry

COMPOSE_REGISTRY = Path(__file__).resolve().parents[3] / "deploy/compose/registry/devices.yaml"

LOAD_REGISTER = {"metric": "load", "address": 4, "type": "uint16", "scale": 0.1}
MODBUS: dict[str, object] = {
    "device_id": "motor-2",
    "protocol": "modbus",
    "host": "sim",
    "unit_id": 2,
    "registers": [LOAD_REGISTER],
}
OPCUA: dict[str, object] = {
    "device_id": "motor-3",
    "protocol": "opcua",
    "endpoint": "opc.tcp://sim:4840/",
    "namespace_uri": "urn:x",
    "nodes": [{"metric": "load", "node": "motor-3.load"}],
}


def test_the_deployed_registry_is_valid() -> None:
    registry = load_registry(COMPOSE_REGISTRY)
    assert [d.device_id for d in registry.modbus()] == ["motor-2"]
    assert [d.device_id for d in registry.opcua()] == ["motor-3"]
    assert registry.device_ids() == ["motor-1", "motor-2", "motor-3"]


def test_protocol_selects_the_device_type() -> None:
    registry = Registry.model_validate({"devices": [MODBUS, OPCUA]})
    assert isinstance(registry.devices[0], ModbusDevice)
    assert isinstance(registry.devices[1], OpcUaDevice)
    assert registry.devices[0].port == 502  # Modbus default


def test_no_path_means_no_registered_devices() -> None:
    assert load_registry(None).devices == []


@pytest.mark.parametrize(
    "devices",
    [
        [MODBUS, MODBUS],  # duplicate device id
        [MODBUS | {"protocol": "profinet"}],
        [MODBUS | {"unit_id": 300}],  # beyond Modbus unit range
        [MODBUS | {"registers": []}],
        [MODBUS | {"registers": [{"metric": "load", "address": 4, "type": "float32", "scale": 1}]}],
        [MODBUS | {"registers": [LOAD_REGISTER, LOAD_REGISTER]}],  # same metric twice
        [MODBUS | {"surprise": True}],  # typo'd field names fail instead of being ignored
        [OPCUA | {"endpoint": "http://sim"}],
        [OPCUA | {"nodes": [{"metric": "pressure", "node": "x"}]}],
    ],
)
def test_invalid_registries_are_rejected(devices: list[dict[str, object]]) -> None:
    with pytest.raises(ValidationError):
        Registry.model_validate({"devices": devices})
