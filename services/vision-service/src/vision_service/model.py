"""Load the vision model and inspect an image (ADR-015).

Like the motor model (ADR-010): files are checked against the model card's SHA-256 before loading,
and a defect is only reported when the classifier is at least 60 % sure (otherwise "ok").
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np

from vision_service.features import FEATURE_NAMES, extract
from vision_service.generator import CLASSES

DECISION_THRESHOLD = 0.6


class ModelIntegrityError(Exception):
    pass


@dataclass(frozen=True)
class Inspection:
    verdict: str  # "pass" or "fail"
    defect: str  # one of CLASSES
    confidence: float
    bbox: tuple[int, int, int, int] | None
    probabilities: dict[str, float]


@dataclass
class VisionModel:
    version: str
    card: dict[str, Any]
    classifier: lgb.Booster

    @classmethod
    def load(cls, directory: Path) -> VisionModel:
        card = json.loads((directory / "model_card.json").read_text())
        if card.get("features") != list(FEATURE_NAMES) or card.get("classes") != list(CLASSES):
            raise ModelIntegrityError("model was trained on different features or classes")
        path = directory / "classifier.txt"
        if hashlib.sha256(path.read_bytes()).hexdigest() != card["sha256"]["classifier.txt"]:
            raise ModelIntegrityError("classifier.txt: checksum mismatch, refusing to load")
        return cls(card["version"], card, lgb.Booster(model_file=str(path)))

    def inspect(self, image: np.ndarray) -> Inspection:
        features, bbox = extract(image)
        probs = self.classifier.predict(np.array([features]))[0]
        best = int(np.argmax(probs))
        if CLASSES[best] != "ok" and probs[best] < DECISION_THRESHOLD:
            best = CLASSES.index("ok")  # not sure enough to fail a part
        defect = CLASSES[best]
        return Inspection(
            verdict="pass" if defect == "ok" else "fail",
            defect=defect,
            confidence=round(float(probs[best]), 4),
            bbox=bbox if defect != "ok" else None,
            probabilities={c: round(float(p), 4) for c, p in zip(CLASSES, probs, strict=True)},
        )
