"""Train all models from simulated episodes and write a versioned model bundle (ADR-010).

    uv run ml-train --episodes 400 --seed 7 --version v1

Steps:
1. Generate labelled windows (dataset.py) and split them BY EPISODE, 80 % train / 20 % test.
2. Isolation Forest on healthy training windows only (anomaly detection).
3. LightGBM: fault classifier (all windows), severity regressor (all windows),
   RUL regressor (windows with an active fault; target log(1 + hours) so errors on short and
   long lifetimes count similarly).
4. Evaluate on the held-out episodes, also through the real serving code (ModelBundle.predict).
5. Write models + model_card.json (metrics, data recipe, file hashes, limitations).
"""

import argparse
import json
import random
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import joblib
import lightgbm as lgb
import numpy as np
from ml_service.bundle import CLASSES, FILES, ModelBundle, sha256
from sklearn.ensemble import IsolationForest
from sklearn.metrics import confusion_matrix, f1_score, mean_absolute_error, roc_auc_score

from iiot_common.features import FEATURE_NAMES
from iiot_common.messages import FeatureVector
from ml_training.dataset import HOP_S, NOTICEABLE, WINDOW_S, Row, generate

ROOT = Path(__file__).resolve().parents[3]
LGB_PARAMS: dict[str, Any] = {
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_data_in_leaf": 40,
    "verbose": -1,
    "seed": 7,
}


def split_by_episode(rows: list[Row], seed: int) -> tuple[list[Row], list[Row]]:
    episodes = sorted({r.episode for r in rows})
    random.Random(seed).shuffle(episodes)  # noqa: S311 - reproducible split, not crypto
    test_eps = set(episodes[: max(1, len(episodes) // 5)])
    return [r for r in rows if r.episode not in test_eps], [
        r for r in rows if r.episode in test_eps
    ]


def matrix(rows: list[Row]) -> np.ndarray:
    return np.array([r.features for r in rows], dtype=float)


def git_commit() -> str:
    """The commit the model was trained from, recorded in the model card for traceability."""
    try:
        out = subprocess.run(  # fixed arguments, no user input
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607 - git from PATH is intended
            capture_output=True,
            text=True,
            check=True,
            cwd=ROOT,
        )
        return out.stdout.strip()
    except OSError, subprocess.CalledProcessError:
        return "unknown"


def train(episodes: int, seed: int, version: str, out_dir: Path) -> dict[str, Any]:
    t0 = time.perf_counter()
    rows = generate(episodes, seed)
    train_rows, test_rows = split_by_episode(rows, seed)
    print(
        f"generated {len(rows):,} windows from {episodes} episodes "
        f"in {time.perf_counter() - t0:.0f}s "
        f"({len(train_rows):,} train / {len(test_rows):,} test)"
    )
    x_train, x_test = matrix(train_rows), matrix(test_rows)
    y_train = np.array([CLASSES.index(r.fault_class) for r in train_rows])
    y_test = np.array([CLASSES.index(r.fault_class) for r in test_rows])

    # 1. Anomaly detection on healthy windows only
    healthy = x_train[np.array([r.severity_level == 0 for r in train_rows])]
    anomaly = IsolationForest(n_estimators=200, random_state=seed).fit(healthy)
    raw_healthy = -anomaly.score_samples(healthy)
    severe = x_train[np.array([r.severity_level > 0.5 for r in train_rows])]
    scaling = {
        "healthy_median": float(np.median(raw_healthy)),
        "fault_p90": float(np.percentile(-anomaly.score_samples(severe), 90)),
    }

    # 2. Fault classifier; inverse-frequency weights so the rare classes matter as much as "none"
    counts = np.bincount(y_train, minlength=len(CLASSES))
    weights = (len(y_train) / (len(CLASSES) * np.maximum(counts, 1)))[y_train]
    classifier = lgb.train(
        {**LGB_PARAMS, "objective": "multiclass", "num_class": len(CLASSES)},
        lgb.Dataset(x_train, y_train, weight=weights, feature_name=list(FEATURE_NAMES)),
        num_boost_round=300,
    )

    # 3. Severity (all windows) and RUL (active faults only)
    severity = lgb.train(
        {**LGB_PARAMS, "objective": "regression"},
        lgb.Dataset(
            x_train,
            np.array([r.severity_level for r in train_rows]),
            feature_name=list(FEATURE_NAMES),
        ),
        num_boost_round=300,
    )
    rul_train = [r for r in train_rows if r.rul_hours is not None]
    rul = lgb.train(
        {**LGB_PARAMS, "objective": "regression_l1"},
        lgb.Dataset(
            matrix(rul_train),
            np.log1p([r.rul_hours for r in rul_train if r.rul_hours is not None]),
            feature_name=list(FEATURE_NAMES),
        ),
        num_boost_round=400,
    )

    # 4. Evaluation on held-out episodes
    predicted = np.argmax(classifier.predict(x_test), axis=1)
    test_faulty = np.array([r.severity_level > 0.3 for r in test_rows])
    test_healthy = np.array([r.severity_level == 0 for r in test_rows])
    mask = test_faulty | test_healthy
    rul_test = [r for r in test_rows if r.rul_hours is not None]
    rul_pred = np.expm1(rul.predict(matrix(rul_test)))
    rul_true = np.array([r.rul_hours for r in rul_test])
    metrics = {
        "fault_class_macro_f1": round(float(f1_score(y_test, predicted, average="macro")), 4),
        "fault_class_accuracy": round(float(np.mean(predicted == y_test)), 4),
        "confusion_matrix": {
            "labels": list(CLASSES),
            "rows_true_cols_predicted": confusion_matrix(
                y_test, predicted, labels=range(len(CLASSES))
            ).tolist(),
        },
        "severity_mae": round(
            float(
                mean_absolute_error(
                    [r.severity_level for r in test_rows], np.clip(severity.predict(x_test), 0, 1)
                )
            ),
            4,
        ),
        "rul_mae_hours": round(float(mean_absolute_error(rul_true, rul_pred)), 4),
        "rul_median_abs_error_hours": round(float(np.median(np.abs(rul_true - rul_pred))), 4),
        "anomaly_auc_healthy_vs_severity_gt_0_3": round(
            float(roc_auc_score(test_faulty[mask], -anomaly.score_samples(x_test[mask]))), 4
        ),
    }

    # 5. Write the bundle, then reload it and run the real serving path on test windows
    target = out_dir / version
    target.mkdir(parents=True, exist_ok=True)
    classifier.save_model(str(target / "classifier.txt"))
    severity.save_model(str(target / "severity.txt"))
    rul.save_model(str(target / "rul.txt"))
    joblib.dump(anomaly, target / "anomaly.joblib", compress=3)
    card = {
        "version": version,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "features": list(FEATURE_NAMES),
        "classes": list(CLASSES),
        "data": {
            "source": "simulator physics model (services/simulator), not real motors",
            "episodes": episodes,
            "seed": seed,
            "windows": len(rows),
            "train_windows": len(train_rows),
            "test_windows": len(test_rows),
            "split": "by episode, 80/20",
            "window_s": WINDOW_S,
            "hop_s": HOP_S,
            "fault_ramp": "log-uniform 2 min to 6 h; 25 % of episodes stay healthy",
            "label_threshold_effect": NOTICEABLE,
        },
        "anomaly_scaling": scaling,
        "metrics_test": metrics,
        "limitations": [
            "Trained only on simulated physics; accuracy on real motors is unknown.",
            "One fault at a time; combined faults were never seen in training.",
            "RUL = time until the simulated fault reaches full severity, "
            "not a certified failure time.",
        ],
        "sha256": {name: sha256(target / name) for name in FILES},
    }
    (target / "model_card.json").write_text(json.dumps(card, indent=2) + "\n")

    bundle = ModelBundle.load(target)
    t_end = datetime(2026, 1, 1, tzinfo=UTC)
    sample = test_rows[:: max(1, len(test_rows) // 300)]
    served = [
        bundle.predict(
            FeatureVector(
                device_id="motor-1",
                window_start=t_end - timedelta(seconds=WINDOW_S),
                window_end=t_end,
                n_samples=WINDOW_S,
                features=dict(zip(FEATURE_NAMES, r.features, strict=True)),
            )
        )
        for r in sample
    ]
    agreement = np.mean(
        [p.fault_class.value == r.fault_class for p, r in zip(served, sample, strict=True)]
    )
    print(
        f"serving path agrees with labels on {agreement:.1%} of {len(sample)} sampled test windows"
    )
    print(json.dumps(metrics, indent=2))
    return card


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--episodes", type=int, default=400)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--version", default="v1")
    parser.add_argument("--out", type=Path, default=ROOT / "ml" / "models")
    args = parser.parse_args()
    train(args.episodes, args.seed, args.version, args.out)


if __name__ == "__main__":
    main()
