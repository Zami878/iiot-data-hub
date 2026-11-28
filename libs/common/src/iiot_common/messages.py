"""Message formats on the internal MQTT topics (ADR-011). Exported as JSON Schema in /contracts.

iiot/v1/readings/{device_id}     ReadingBatch   (Device Layer -> Feature service)
iiot/v1/features/{device_id}     FeatureVector  (Feature service -> ML service)
iiot/v1/predictions/{device_id}  Prediction     (ML service -> API gateway)
"""

import re
from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from iiot_common.features import FEATURE_NAMES
from iiot_common.reading import ID_PATTERN, Reading

READINGS_TOPIC = "iiot/v1/readings/{device_id}"
FEATURES_TOPIC = "iiot/v1/features/{device_id}"
PREDICTIONS_TOPIC = "iiot/v1/predictions/{device_id}"

MAX_BATCH = 1000


def device_from_topic(topic: str, template: str) -> str:
    """Extract and validate {device_id} from a concrete topic, or raise ValueError."""
    prefix = template.removesuffix("{device_id}")
    if not topic.startswith(prefix):
        raise ValueError(f"topic {topic!r} does not match {template!r}")
    device_id = topic.removeprefix(prefix)
    if not re.fullmatch(ID_PATTERN, device_id):
        raise ValueError(f"invalid device id in topic {topic!r}")
    return device_id


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ReadingBatch(_Message):
    """Canonical readings of one device, normally one sample of all its metrics."""

    schema_version: Literal[1] = 1
    device_id: str = Field(pattern=ID_PATTERN)
    readings: list[Reading] = Field(min_length=1, max_length=MAX_BATCH)

    @model_validator(mode="after")
    def _one_device(self) -> ReadingBatch:
        if any(r.device_id != self.device_id for r in self.readings):
            raise ValueError("every reading in a batch must belong to the batch's device")
        return self


class FeatureVector(_Message):
    """Statistics of one device over one time window (see iiot_common.features)."""

    schema_version: Literal[1] = 1
    device_id: str = Field(pattern=ID_PATTERN)
    window_start: AwareDatetime
    window_end: AwareDatetime
    n_samples: int = Field(ge=1, description="fewest samples of any metric in the window")
    features: dict[str, float]

    @field_validator("features")
    @classmethod
    def _complete(cls, features: dict[str, float]) -> dict[str, float]:
        if set(features) != set(FEATURE_NAMES):
            missing = sorted(set(FEATURE_NAMES) - set(features))
            extra = sorted(set(features) - set(FEATURE_NAMES))
            raise ValueError(f"feature set mismatch: missing={missing} extra={extra}")
        return features


class FaultClass(StrEnum):
    NONE = "none"
    BEARING_WEAR = "bearing_wear"
    OVERHEATING = "overheating"
    IMBALANCE = "imbalance"
    ELECTRICAL = "electrical"


class Severity(StrEnum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Factor(_Message):
    """One input that pushed the prediction, from SHAP (see ADR-010)."""

    feature: str
    label: str = Field(description="human-readable name, e.g. 'Vibration RMS'")
    value: float = Field(description="the feature's value in this window")
    impact: float = Field(description="how much it pushed towards the predicted class")


class Prediction(_Message):
    """The ML service's assessment of one device for one feature window."""

    schema_version: Literal[1] = 1
    device_id: str = Field(pattern=ID_PATTERN)
    ts: AwareDatetime = Field(description="end of the feature window this prediction is for")
    model_version: str
    anomaly_score: float = Field(
        ge=0, le=1, description="0 = like healthy training data, 1 = very unusual"
    )
    fault_class: FaultClass
    fault_probability: float = Field(ge=0, le=1)
    severity: Severity
    severity_level: float = Field(ge=0, le=1)
    rul_hours: float | None = Field(ge=0, description="time until full severity; None when healthy")
    health_score: float = Field(ge=0, le=100, description="100 = healthy")
    explanation: str
    top_factors: list[Factor] = Field(default_factory=list, max_length=10)
