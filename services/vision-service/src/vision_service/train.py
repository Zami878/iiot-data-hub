"""Train the defect classifier on synthetic images and write a versioned bundle (ADR-015).

    uv run vision-train --per-class 1200 --seed 11 --version vision-v1

Balanced classes for training (the live line has about 10 % defects); held-out test set from a
different seed. Also measures localisation: does the predicted box overlap the true defect?
"""

import argparse
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import lightgbm as lgb
import numpy as np

from vision_service.features import FEATURE_NAMES, extract
from vision_service.generator import CLASSES, Sample, generate

ROOT = Path(__file__).resolve().parents[4]


def dataset(per_class: int, seed: int) -> list[Sample]:
    rng = np.random.default_rng(seed)
    return [generate(rng, label) for label in CLASSES for _ in range(per_class)]


def iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]) + 1)
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]) + 1)
    inter = ix * iy

    def area(r: tuple[int, int, int, int]) -> int:
        return (r[2] - r[0] + 1) * (r[3] - r[1] + 1)

    return float(inter / (area(a) + area(b) - inter))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-class", type=int, default=1200)
    parser.add_argument("--seed", type=int, default=11)
    parser.add_argument("--version", default="vision-v1")
    parser.add_argument("--out", type=Path, default=ROOT / "ml" / "models")
    args = parser.parse_args()

    t0 = time.perf_counter()
    train = dataset(args.per_class, args.seed)
    test = dataset(args.per_class // 4, args.seed + 1000)  # different seed: unseen images
    x_train = np.array([extract(s.image)[0] for s in train])
    y_train = np.array([CLASSES.index(s.label) for s in train])
    print(
        f"generated and featurised {len(train)} train / {len(test)} test images "
        f"in {time.perf_counter() - t0:.0f}s"
    )

    booster = lgb.train(
        {
            "objective": "multiclass",
            "num_class": len(CLASSES),
            "learning_rate": 0.05,
            "num_leaves": 15,
            "min_data_in_leaf": 20,
            "verbose": -1,
            "seed": args.seed,
        },
        lgb.Dataset(x_train, y_train, feature_name=list(FEATURE_NAMES)),
        num_boost_round=250,
    )
    target = args.out / args.version
    target.mkdir(parents=True, exist_ok=True)
    booster.save_model(str(target / "classifier.txt"))

    # Evaluate through the real serving code
    from vision_service.model import VisionModel

    card_stub = {
        "version": args.version,
        "features": list(FEATURE_NAMES),
        "classes": list(CLASSES),
        "sha256": {
            "classifier.txt": hashlib.sha256((target / "classifier.txt").read_bytes()).hexdigest()
        },
    }
    (target / "model_card.json").write_text(json.dumps(card_stub))
    model = VisionModel.load(target)
    confusion = np.zeros((len(CLASSES), len(CLASSES)), dtype=int)
    ious = []
    for s in test:
        result = model.inspect(s.image)
        confusion[CLASSES.index(s.label), CLASSES.index(result.defect)] += 1
        if s.bbox and result.bbox:
            ious.append(iou(s.bbox, result.bbox))
    accuracy = float(np.trace(confusion) / confusion.sum())
    defective = [i for i, c in enumerate(CLASSES) if c != "ok"]
    missed = int(confusion[defective, 0].sum())
    false_alarms = int(confusion[0, defective].sum())
    metrics = {
        "accuracy": round(accuracy, 4),
        "defects_missed": missed,
        "false_alarms": false_alarms,
        "test_images": len(test),
        "median_box_iou": round(float(np.median(ious)), 3) if ious else None,
        "confusion_matrix": {
            "labels": list(CLASSES),
            "rows_true_cols_predicted": confusion.tolist(),
        },
    }
    card = {
        **card_stub,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "data": {
            "source": "synthetic generator (services/vision-service/generator.py), not real photos",
            "per_class": args.per_class,
            "seed": args.seed,
            "test_seed": args.seed + 1000,
        },
        "decision_threshold": 0.6,
        "metrics_test": metrics,
        "limitations": [
            "Trained only on synthetic plates; accuracy on real camera images is unknown.",
            "One defect per image; overlapping defects were never seen.",
        ],
    }
    (target / "model_card.json").write_text(json.dumps(card, indent=2) + "\n")
    print(json.dumps({k: v for k, v in metrics.items() if k != "confusion_matrix"}, indent=2))
    for label, row in zip(CLASSES, confusion.tolist(), strict=True):
        print(f"{label:8}", row)


if __name__ == "__main__":
    main()
