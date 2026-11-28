"""The canonical reading: the one format every protocol is converted into.

Whatever a device speaks (MQTT JSON, Modbus registers, OPC UA nodes), the Device Layer
turns each measured value into one `Reading`. Everything downstream only knows this shape,
so adding a new protocol never changes the database, the API or the ML code.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Final, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationInfo, field_validator

SCHEMA_VERSION: Final = 1

# Lowercase letters, digits and dashes: safe in MQTT topics, URLs and database tags.
ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,63}$"


class Metric(StrEnum):
    TEMPERATURE = "temperature"
    VIBRATION = "vibration"
    CURRENT = "current"
    SPEED = "speed"
    LOAD = "load"


# The unit each metric is always stored in. Adapters convert to these before creating a Reading.
METRIC_UNITS: dict[Metric, str] = {
    Metric.TEMPERATURE: "degC",
    Metric.VIBRATION: "mm/s",  # RMS vibration velocity, the usual ISO 10816 measure
    Metric.CURRENT: "A",
    Metric.SPEED: "rpm",
    Metric.LOAD: "percent",
}


class Quality(StrEnum):
    """How much to trust a value (an idea borrowed from OPC UA status codes)."""

    GOOD = "good"
    STALE = "stale"  # the device stopped updating; this is the last known value
    BAD = "bad"  # the device or adapter reported an error


class SourceProtocol(StrEnum):
    MQTT = "mqtt"
    MODBUS = "modbus"
    OPCUA = "opcua"


class Reading(BaseModel):
    """One measured value from one device at one moment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = SCHEMA_VERSION
    device_id: str = Field(pattern=ID_PATTERN, examples=["motor-1"])
    metric: Metric
    value: float = Field(allow_inf_nan=False)
    unit: str
    ts: AwareDatetime = Field(description="Measurement time, timezone-aware, stored as UTC")
    quality: Quality = Quality.GOOD
    source_protocol: SourceProtocol

    @field_validator("ts")
    @classmethod
    def _to_utc(cls, ts: datetime) -> datetime:
        return ts.astimezone(UTC)

    @field_validator("unit")
    @classmethod
    def _unit_matches_metric(cls, unit: str, info: ValidationInfo) -> str:
        metric = info.data.get("metric")  # absent if the metric itself failed validation
        if metric is not None and METRIC_UNITS[metric] != unit:
            raise ValueError(f"unit for {metric} must be {METRIC_UNITS[metric]!r}, got {unit!r}")
        return unit
