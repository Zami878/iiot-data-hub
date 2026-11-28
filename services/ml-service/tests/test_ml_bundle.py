"""Tests against the committed model v1 using windows produced by the real simulator physics."""

import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from iiot_common.features import FEATURE_NAMES
from iiot_common.messages import FaultClass, FeatureVector, Severity
from ml_service.bundle import ModelBundle, ModelIntegrityError, feature_label, severity_bucket

MODEL_DIR = Path(__file__).resolve().parents[3] / "ml" / "models" / "v1"
T = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def bundle() -> ModelBundle:
    return ModelBundle.load(MODEL_DIR)


def simulated_vector(
    fault: str | None, progress_s: int, ramp_s: float = 600, seed: int = 3
) -> FeatureVector:
    """Run the simulator's physics and take the last 60 s window, exactly like training."""
    from ml_training.dataset import window_features
    from simulator.model import FaultType, build_motor

    motor = build_motor(index=2, seed=seed)
    samples = [motor.step(1.0) for _ in range(300)]
    if fault is not None:
        motor.inject(FaultType(fault), severity=1.0, ramp_s=ramp_s)
        samples += [motor.step(1.0) for _ in range(progress_s)]
    values = window_features(samples)
    return FeatureVector(
        device_id="motor-2",
        window_start=T - timedelta(seconds=60),
        window_end=T,
        n_samples=60,
        features=dict(zip(FEATURE_NAMES, values, strict=True)),
    )


def test_healthy_motor_is_healthy(bundle: ModelBundle) -> None:
    p = bundle.predict(simulated_vector(None, 0))
    assert p.fault_class is FaultClass.NONE
    assert p.severity is Severity.NONE
    assert p.rul_hours is None
    assert p.health_score > 70
    assert p.model_version == "v1"


@pytest.mark.parametrize("fault", ["bearing_wear", "overheating", "imbalance", "electrical"])
def test_advanced_faults_are_recognised(bundle: ModelBundle, fault: str) -> None:
    p = bundle.predict(simulated_vector(fault, progress_s=540, ramp_s=600))  # 90 % into the ramp
    assert p.fault_class.value == fault, p.explanation
    assert p.severity in (Severity.MEDIUM, Severity.HIGH)
    assert p.rul_hours is not None
    assert p.rul_hours < 1.0  # about 1 minute left in truth; must not claim hours
    assert p.health_score < 70
    assert p.top_factors, "an explanation must name at least one factor"
    assert p.explanation.startswith(("Bearing", "Overheating", "Imbalance", "Electrical"))


def test_tampered_model_is_refused(tmp_path: Path) -> None:
    copy = tmp_path / "v1"
    shutil.copytree(MODEL_DIR, copy)
    with (copy / "anomaly.joblib").open("ab") as f:
        f.write(b"tampered")
    with pytest.raises(ModelIntegrityError, match="checksum"):
        ModelBundle.load(copy)


def test_feature_set_mismatch_is_refused(tmp_path: Path) -> None:
    copy = tmp_path / "v1"
    shutil.copytree(MODEL_DIR, copy)
    card = json.loads((copy / "model_card.json").read_text())
    card["features"] = card["features"][:-1]
    (copy / "model_card.json").write_text(json.dumps(card))
    with pytest.raises(ModelIntegrityError, match="feature set"):
        ModelBundle.load(copy)


def test_helpers() -> None:
    assert feature_label("vibration_rms") == "Vibration RMS"
    assert feature_label("temperature_slope") == "Temperature trend per min"
    assert severity_bucket(0.0) is Severity.NONE
    assert severity_bucket(0.2) is Severity.LOW
    assert severity_bucket(0.5) is Severity.MEDIUM
    assert severity_bucket(0.9) is Severity.HIGH


def test_unsure_fault_predictions_are_reported_as_none(
    bundle: ModelBundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 55 % bearing-wear guess on a healthy motor must not raise an alarm."""
    import numpy as np

    unsure = np.array([[0.40, 0.55, 0.02, 0.02, 0.01]])
    original = bundle.classifier.predict  # SHAP calls predict with extra arguments: pass those on

    def fake_predict(x: Any, **kwargs: Any) -> Any:
        return original(x, **kwargs) if kwargs else unsure

    monkeypatch.setattr(bundle.classifier, "predict", fake_predict)
    p = bundle.predict(simulated_vector(None, 0))
    assert p.fault_class is FaultClass.NONE
    assert p.fault_probability == pytest.approx(0.40)
    assert p.rul_hours is None
