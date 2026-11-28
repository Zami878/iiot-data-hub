"""Device registry: the plant's list of devices and how to read them, loaded from YAML.

It is the single source of truth for "which motors exist":
- the Device Layer reads it to know which Modbus/OPC UA devices to poll or subscribe to;
- the API reads it to list the plant's motors, so a motor that stops reporting still shows up
  (as "no data") and data from an unknown source never appears as a plant motor.

Onboarding a device means adding an entry here, not writing code. Each entry is validated at
startup, so a typo fails loudly instead of producing wrong data later.

Example:

    devices:
      - device_id: motor-2
        protocol: modbus
        host: simulator
        port: 5020
        unit_id: 2
        poll_interval_s: 1.0
        heartbeat_address: 5          # optional: a counter that must change between polls
        registers:
          - {metric: temperature, address: 0, type: int16, scale: 0.1}
      - device_id: motor-3
        protocol: opcua
        endpoint: opc.tcp://simulator:4840/iiot/
        namespace_uri: urn:iiot-data-hub:simulator
        nodes:
          - {metric: temperature, node: motor-3.temperature}

Scales must produce values in the metric's canonical unit (see iiot_common.reading.METRIC_UNITS).
"""

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from iiot_common.reading import ID_PATTERN, Metric


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RegisterSpec(_Strict):
    metric: Metric
    address: int = Field(ge=0, le=65535)
    type: Literal["int16", "uint16"]
    scale: float = Field(gt=0)


class ModbusDevice(_Strict):
    device_id: str = Field(pattern=ID_PATTERN)
    protocol: Literal["modbus"]
    host: str
    port: int = Field(default=502, ge=1, le=65535)
    unit_id: int = Field(ge=0, le=247)  # the Modbus standard's valid unit addresses
    poll_interval_s: float = Field(default=1.0, ge=0.1, le=3600)
    timeout_s: float = Field(default=2.0, gt=0, le=30)
    heartbeat_address: int | None = Field(default=None, ge=0, le=65535)
    registers: list[RegisterSpec] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_metrics(self) -> ModbusDevice:
        metrics = [r.metric for r in self.registers]
        if len(set(metrics)) != len(metrics):
            raise ValueError(f"{self.device_id}: a metric is mapped twice")
        return self


class NodeSpec(_Strict):
    metric: Metric
    node: str = Field(min_length=1, description="string node identifier within the namespace")


class OpcUaDevice(_Strict):
    device_id: str = Field(pattern=ID_PATTERN)
    protocol: Literal["opcua"]
    endpoint: str = Field(pattern=r"^opc\.tcp://")
    namespace_uri: str
    sampling_interval_ms: int = Field(default=1000, ge=50, le=3_600_000)
    nodes: list[NodeSpec] = Field(min_length=1)


class MqttDevice(_Strict):
    """MQTT devices push to devices/{id}/telemetry; the entry only says the device exists."""

    device_id: str = Field(pattern=ID_PATTERN)
    protocol: Literal["mqtt"]


DeviceSpec = Annotated[MqttDevice | ModbusDevice | OpcUaDevice, Field(discriminator="protocol")]


class Registry(_Strict):
    devices: list[DeviceSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self) -> Registry:
        ids = [d.device_id for d in self.devices]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate device_id in registry")
        return self

    def device_ids(self) -> list[str]:
        return [d.device_id for d in self.devices]

    def modbus(self) -> list[ModbusDevice]:
        return [d for d in self.devices if isinstance(d, ModbusDevice)]

    def opcua(self) -> list[OpcUaDevice]:
        return [d for d in self.devices if isinstance(d, OpcUaDevice)]


def load_registry(path: Path | None) -> Registry:
    if path is None:
        return Registry()
    data = yaml.safe_load(path.read_text())  # safe_load: YAML can't create arbitrary objects
    return Registry.model_validate(data or {})
