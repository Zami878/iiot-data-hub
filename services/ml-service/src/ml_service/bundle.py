"""A trained model version on disk, and inference from a FeatureVector to a Prediction.

Layout of `models/<version>/` (written by ml_training.train):

    model_card.json   what was trained, how, how well, and a SHA-256 per file below
    classifier.txt    LightGBM fault classifier   (LightGBM's own text format)
    severity.txt      LightGBM severity regressor
    rul.txt           LightGBM RUL regressor (trained on log(1 + hours))
    anomaly.joblib    scikit-learn Isolation Forest (joblib/pickle)

Security: pickle files can run code when loaded, so `load()` verifies every file's SHA-256
against the model card first and refuses to load anything that doesn't match.

How the outputs are combined (ADR-010):
- anomaly_score: Isolation Forest score scaled so the healthy median is 0 and the 90th percentile
  of severe-fault windows is 1, clipped to 0..1.
- severity: the regressor's 0..1 level, bucketed none/low/medium/high; "none" if no fault.
- rul_hours: only when a fault is predicted.
- health_score = 100 * (1 - risk), risk = max(0.5 * anomaly, p(fault) * severity_level).
  A formula, not a model, so its meaning stays stable and explainable.
"""

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import lightgbm as lgb
import numpy as np
import shap

from iiot_common.features import FEATURE_NAMES
from iiot_common.messages import Factor, FaultClass, FeatureVector, Prediction, Severity

CLASSES: tuple[str, ...] = tuple(c.value for c in FaultClass)  # model output order

# A fault is only reported when the classifier is at least this sure; below it the window is
# reported as "none". Without this rule, a healthy motor whose windows sit near a class boundary
# flickers between "healthy" and "watch" (observed on the live stack, 2026-11-29).
FAULT_DECISION_THRESHOLD = 0.6
FILES = ("classifier.txt", "severity.txt", "rul.txt", "anomaly.joblib")

FEATURE_LABELS: dict[str, str] = {
    "temperature": "Temperature",
    "vibration": "Vibration",
    "current": "Current",
    "speed": "Speed",
    "load": "Load",
    "mean": "average",
    "std": "variation",
    "min": "minimum",
    "max": "maximum",
    "slope": "trend per min",
    "rms": "RMS",
    "p2p": "peak-to-peak",
    "kurtosis": "spikiness",
}
FAULT_LABELS = {
    "none": "No fault",
    "bearing_wear": "Bearing wear",
    "overheating": "Overheating",
    "imbalance": "Imbalance",
    "electrical": "Electrical fault",
}


def feature_label(name: str) -> str:
    metric, _, stat = name.partition("_")
    return f"{FEATURE_LABELS.get(metric, metric)} {FEATURE_LABELS.get(stat, stat)}"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ModelIntegrityError(Exception):
    pass


def severity_bucket(level: float) -> Severity:
    if level < 0.05:
        return Severity.NONE
    if level < 1 / 3:
        return Severity.LOW
    if level < 2 / 3:
        return Severity.MEDIUM
    return Severity.HIGH


@dataclass
class ModelBundle:
    version: str
    card: dict[str, Any]
    classifier: lgb.Booster
    severity: lgb.Booster
    rul: lgb.Booster
    anomaly: Any  # sklearn IsolationForest
    _explainer: Any = None

    @classmethod
    def load(cls, directory: Path) -> ModelBundle:
        card = json.loads((directory / "model_card.json").read_text())
        if card.get("features") != list(FEATURE_NAMES):
            raise ModelIntegrityError("model was trained on a different feature set")
        for name in FILES:
            expected = card["sha256"].get(name)
            if expected is None or sha256(directory / name) != expected:
                raise ModelIntegrityError(f"{name}: checksum mismatch, refusing to load")
        return cls(
            version=card["version"],
            card=card,
            classifier=lgb.Booster(model_file=str(directory / "classifier.txt")),
            severity=lgb.Booster(model_file=str(directory / "severity.txt")),
            rul=lgb.Booster(model_file=str(directory / "rul.txt")),
            anomaly=joblib.load(directory / "anomaly.joblib"),  # hash verified above
        )

    def anomaly_score(self, x: np.ndarray) -> float:
        raw = float(-self.anomaly.score_samples(x)[0])  # higher = more unusual
        low, high = (
            self.card["anomaly_scaling"]["healthy_median"],
            self.card["anomaly_scaling"]["fault_p90"],
        )
        return float(np.clip((raw - low) / (high - low), 0.0, 1.0))

    def _factors(self, x: np.ndarray, class_index: int) -> list[Factor]:
        if self._explainer is None:
            self._explainer = shap.TreeExplainer(self.classifier)
        values = np.asarray(self._explainer.shap_values(x))
        # multiclass SHAP output is (rows, features, classes) in recent SHAP versions
        contrib = values[0, :, class_index] if values.ndim == 3 else values[class_index][0]
        order = np.argsort(-contrib)[:4]
        return [
            Factor(
                feature=FEATURE_NAMES[i],
                label=feature_label(FEATURE_NAMES[i]),
                value=round(float(x[0, i]), 4),
                impact=round(float(contrib[i]), 4),
            )
            for i in order
            if contrib[i] > 0
        ]

    def predict(self, vector: FeatureVector) -> Prediction:
        x = np.array([[vector.features[name] for name in FEATURE_NAMES]], dtype=float)
        probabilities = self.classifier.predict(x)[0]
        class_index = int(np.argmax(probabilities))
        if CLASSES[class_index] != "none" and probabilities[class_index] < FAULT_DECISION_THRESHOLD:
            class_index = CLASSES.index("none")  # not sure enough: don't raise an alarm
        fault = FaultClass(CLASSES[class_index])
        p_fault = float(probabilities[class_index])
        anomaly = self.anomaly_score(x)

        if fault is FaultClass.NONE:
            level, rul = 0.0, None
        else:
            level = float(np.clip(self.severity.predict(x)[0], 0.0, 1.0))
            rul = max(float(math.expm1(self.rul.predict(x)[0])), 0.0)
        risk = max(0.5 * anomaly, (p_fault * level) if fault is not FaultClass.NONE else 0.0)
        factors = self._factors(x, class_index)
        reasons = ", ".join(f"{f.label} {f.value:g}" for f in factors[:3])
        explanation = f"{FAULT_LABELS[fault.value]} ({p_fault:.0%} confidence)"
        if reasons:
            explanation += f": driven by {reasons}"

        return Prediction(
            device_id=vector.device_id,
            ts=vector.window_end,
            model_version=self.version,
            anomaly_score=round(anomaly, 4),
            fault_class=fault,
            fault_probability=round(p_fault, 4),
            severity=severity_bucket(level) if fault is not FaultClass.NONE else Severity.NONE,
            severity_level=round(level, 4),
            rul_hours=None if rul is None else round(rul, 3),
            health_score=round(100 * (1 - risk), 1),
            explanation=explanation,
            top_factors=factors,
        )
