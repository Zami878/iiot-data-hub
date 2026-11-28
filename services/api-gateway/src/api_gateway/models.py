"""Response shapes. FastAPI turns these into the OpenAPI spec at /docs automatically."""

from datetime import datetime

from pydantic import BaseModel

from iiot_common.messages import Factor, FaultClass, Severity
from iiot_common.reading import Metric, Quality, SourceProtocol


class LatestValue(BaseModel):
    metric: Metric
    value: float
    unit: str
    quality: Quality
    source_protocol: SourceProtocol
    ts: datetime
    age_s: float


class LatestReadings(BaseModel):
    device_id: str
    values: list[LatestValue]


class MotorList(BaseModel):
    motors: list[str]


class PredictionView(BaseModel):
    device_id: str
    ts: datetime
    age_s: float
    model_version: str
    anomaly_score: float
    fault_class: FaultClass
    fault_probability: float
    severity: Severity
    severity_level: float
    rul_hours: float | None
    health_score: float
    explanation: str
    top_factors: list[Factor]


class HistoryPoint(BaseModel):
    t: datetime
    v: float


class History(BaseModel):
    device_id: str
    metric: Metric
    minutes: int
    bin_s: int
    points: list[HistoryPoint]


class MotorSummary(BaseModel):
    device_id: str
    values: list[LatestValue]
    prediction: PredictionView | None


class Overview(BaseModel):
    motors: list[MotorSummary]
