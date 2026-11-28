from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from iiot_common.features import FEATURE_NAMES
from iiot_common.messages import (
    FEATURES_TOPIC,
    READINGS_TOPIC,
    FeatureVector,
    Prediction,
    ReadingBatch,
    device_from_topic,
)
from iiot_common.reading import Reading
from iiot_common.storage import feature_line, prediction_line

T = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)


def reading(device: str) -> Reading:
    return Reading.model_validate(
        {
            "device_id": device,
            "metric": "load",
            "value": 1,
            "unit": "percent",
            "ts": T,
            "source_protocol": "mqtt",
        }
    )


def test_device_from_topic() -> None:
    assert device_from_topic("iiot/v1/readings/motor-1", READINGS_TOPIC) == "motor-1"
    for bad in ("iiot/v1/readings/a/b", "iiot/v1/features/motor-1", "iiot/v1/readings/", "x"):
        with pytest.raises(ValueError, match="topic"):
            device_from_topic(bad, READINGS_TOPIC)
    assert device_from_topic("iiot/v1/features/motor-2", FEATURES_TOPIC) == "motor-2"


def test_batch_must_belong_to_one_device() -> None:
    ReadingBatch(device_id="motor-1", readings=[reading("motor-1")])
    with pytest.raises(ValidationError):
        ReadingBatch(device_id="motor-1", readings=[reading("motor-2")])
    with pytest.raises(ValidationError):
        ReadingBatch(device_id="motor-1", readings=[])


def vector(**features: float) -> FeatureVector:
    return FeatureVector(
        device_id="motor-1",
        window_start=T,
        window_end=T,
        n_samples=60,
        features={name: 0.0 for name in FEATURE_NAMES} | features,
    )


def test_feature_vector_must_be_complete() -> None:
    vector()
    with pytest.raises(ValidationError, match="extra"):
        vector(made_up=1.0)
    with pytest.raises(ValidationError, match="missing"):
        FeatureVector(device_id="motor-1", window_start=T, window_end=T, n_samples=1, features={})


def test_line_protocol_for_features_and_predictions() -> None:
    line = feature_line(vector(load_mean=65.5))
    assert line.startswith("features,device_id=motor-1 ")
    assert "load_mean=65.5" in line
    assert line.endswith(" 1795946400000000000")

    prediction = Prediction(
        device_id="motor-1",
        ts=T,
        model_version="v1",
        anomaly_score=0.1,
        fault_class="none",
        fault_probability=0.9,
        severity="none",
        severity_level=0.0,
        rul_hours=None,
        health_score=95.0,
        explanation='all "normal"',
    )
    line = prediction_line(prediction)
    assert "rul_hours" not in line  # omitted, not written as null
    assert r'explanation="all \"normal\""' in line
