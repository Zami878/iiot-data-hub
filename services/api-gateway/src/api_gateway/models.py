"""Response shapes. FastAPI turns these into the OpenAPI spec at /docs automatically."""

from datetime import datetime

from pydantic import BaseModel

from iiot_common.reading import Metric, Quality


class LatestValue(BaseModel):
    metric: Metric
    value: float
    unit: str
    quality: Quality
    ts: datetime
    age_s: float


class LatestReadings(BaseModel):
    device_id: str
    values: list[LatestValue]


class MotorList(BaseModel):
    motors: list[str]
