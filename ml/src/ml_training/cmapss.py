"""Benchmark our RUL approach on NASA's C-MAPSS turbofan dataset (ADR-017).

    uv run ml-cmapss            # downloads the data once (12 MB, hash-checked), runs FD001-FD004

Why: our own models are trained and scored on our own simulator, which says little about how
good the method is. C-MAPSS is the standard public benchmark for remaining useful life (RUL), so
scoring the same recipe (window features + LightGBM) on it gives a number others can compare.

Recipe, per subset (FD001..FD004):
1. Each row is one engine cycle: unit, cycle, 3 operating settings, 21 sensors.
2. Operating conditions: FD002/FD004 fly in 6 regimes that shift every sensor. We find the
   regimes with k-means on the settings and z-score each sensor within its regime, so the model
   sees wear, not altitude. FD001/FD003 have one regime (k=1, plain z-scores).
3. Features at cycle t: for each informative sensor, the mean of the last 5 cycles, the mean,
   std and slope of the last 30 cycles; plus the engine's age in cycles.
4. Target: RUL capped at 125 cycles ("piecewise linear"). Early in life nothing is visible in the
   sensors, so the usual convention treats a young engine as "125 or more".
5. Train on the training engines (20 % of engines held out to pick the number of trees, then
   refit on all), and score once on NASA's official test engines at their last cycle.

Scores: RMSE (lower is better) and NASA's asymmetric score, which punishes predicting failure too
late more than too early. We also score two baselines on the same features so the gain is visible.
"""

import argparse
import hashlib
import io
import json
import random
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
from sklearn.cluster import KMeans
from sklearn.linear_model import Ridge

ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = ROOT / "data" / "cmapss"  # gitignored; the dataset is downloaded, never committed
OUT_DIR = ROOT / "ml" / "benchmarks" / "cmapss"

# NASA's own mirror of the Prognostics Center of Excellence data repository.
URL = "https://phm-datasets.s3.amazonaws.com/NASA/6.+Turbofan+Engine+Degradation+Simulation+Data+Set.zip"
SHA256 = "c9c5dec12a945a82e8bb4446589d7fb3cc057b5e5d81fa1a12e25ee9912ad3b2"
SUBSETS = ("FD001", "FD002", "FD003", "FD004")
REGIMES = {"FD001": 1, "FD002": 6, "FD003": 1, "FD004": 6}

RUL_CAP = 125
SEEDS = (7, 8, 9)
WINDOW = 30
SHORT = 5
N_SENSORS = 21
MIN_STD = 1e-3  # a sensor whose normalised spread is below this carries no information
LGB_PARAMS: dict[str, Any] = {
    "objective": "regression",
    "learning_rate": 0.03,
    "num_leaves": 31,
    "min_data_in_leaf": 50,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "verbose": -1,
    "seed": 7,
}


# ---------------------------------------------------------------- data


def fetch(data_dir: Path = DATA_DIR) -> Path:
    """Download and unpack the dataset once. The download is checked against a pinned hash, and
    only the expected file names are extracted (nothing from the archive picks a path)."""
    wanted = {f"{kind}_{s}.txt" for s in SUBSETS for kind in ("train", "test", "RUL")}
    if all((data_dir / name).exists() for name in wanted):
        return data_dir
    print(f"downloading C-MAPSS from {URL}")
    with urllib.request.urlopen(URL, timeout=120) as resp:
        blob = resp.read()
    digest = hashlib.sha256(blob).hexdigest()
    if digest != SHA256:
        raise RuntimeError(f"C-MAPSS download hash mismatch: {digest}")
    with zipfile.ZipFile(io.BytesIO(blob)) as outer:
        inner_name = next(n for n in outer.namelist() if n.endswith("CMAPSSData.zip"))
        inner_blob = outer.read(inner_name)
    data_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(inner_blob)) as inner:
        for name in wanted:
            (data_dir / name).write_bytes(inner.read(name))
    return data_dir


@dataclass(frozen=True)
class Subset:
    train: np.ndarray  # rows: unit, cycle, 3 settings, 21 sensors
    test: np.ndarray
    test_rul: np.ndarray  # true RUL after each test engine's last cycle, in unit order


def load(subset: str, data_dir: Path = DATA_DIR) -> Subset:
    def read(name: str) -> np.ndarray:
        return np.loadtxt(data_dir / f"{name}_{subset}.txt")

    return Subset(train=read("train"), test=read("test"), test_rul=read("RUL").reshape(-1))


# ---------------------------------------------------------------- features


def train_targets(data: np.ndarray, cap: int = RUL_CAP) -> np.ndarray:
    """RUL for each training row: cycles until that engine's last (failure) cycle, capped."""
    units, cycles = data[:, 0], data[:, 1]
    last = {u: cycles[units == u].max() for u in np.unique(units)}
    rul = np.array([last[u] for u in units]) - cycles
    return np.asarray(np.minimum(rul, cap))


@dataclass
class Normaliser:
    """Per-regime z-scores, fitted on training data only (no test leakage)."""

    regimes: KMeans
    mean: np.ndarray  # (n_regimes, 21)
    std: np.ndarray
    keep: np.ndarray  # indices of informative sensors

    @classmethod
    def fit(cls, data: np.ndarray, n_regimes: int) -> Normaliser:
        settings, sensors = data[:, 2:5], data[:, 5:]
        km = KMeans(n_clusters=n_regimes, n_init=10, random_state=7).fit(settings)
        labels = km.labels_
        mean = np.array([sensors[labels == k].mean(axis=0) for k in range(n_regimes)])
        std = np.array([sensors[labels == k].std(axis=0) for k in range(n_regimes)])
        std = np.where(std < 1e-9, 1.0, std)  # constant sensors: avoid dividing by zero
        z = (sensors - mean[labels]) / std[labels]
        keep = np.flatnonzero(z.std(axis=0) > MIN_STD)
        return cls(km, mean, std, keep)

    def transform(self, data: np.ndarray) -> np.ndarray:
        labels = self.regimes.predict(data[:, 2:5])
        z = (data[:, 5:] - self.mean[labels]) / self.std[labels]
        return np.asarray(z[:, self.keep])


def slope(y: np.ndarray) -> np.ndarray:
    """Least-squares slope per column (per cycle); 0 for a single point."""
    n = y.shape[0]
    if n < 2:
        return np.zeros(y.shape[1])
    x = np.arange(n) - (n - 1) / 2
    return np.asarray((x @ (y - y.mean(axis=0))) / (x @ x))


def window_features(z: np.ndarray, age: float) -> np.ndarray:
    """Features from one engine's normalised history up to now (last row = now)."""
    w = z[-WINDOW:]
    return np.concatenate([z[-SHORT:].mean(axis=0), w.mean(axis=0), w.std(axis=0), slope(w), [age]])


def feature_names(sensors: list[str]) -> list[str]:
    return [f"{s}_{kind}" for kind in ("last5", "mean30", "std30", "slope30") for s in sensors] + [
        "age_cycles"
    ]


def featurise(data: np.ndarray, norm: Normaliser, last_only: bool) -> tuple[np.ndarray, np.ndarray]:
    """One feature row per cycle (training) or per engine at its last cycle (test).
    Returns (features, row index into data) so targets can be lined up."""
    z = norm.transform(data)
    rows, index = [], []
    for u in np.unique(data[:, 0]):
        idx = np.flatnonzero(data[:, 0] == u)
        idx = idx[np.argsort(data[idx, 1])]
        ends = [len(idx)] if last_only else range(1, len(idx) + 1)
        for end in ends:
            rows.append(window_features(z[idx[:end]], float(data[idx[end - 1], 1])))
            index.append(idx[end - 1])
    return np.array(rows), np.array(index)


# ---------------------------------------------------------------- scoring


def rmse(pred: np.ndarray, true: np.ndarray) -> float:
    return float(np.sqrt(np.mean((pred - true) ** 2)))


def nasa_score(pred: np.ndarray, true: np.ndarray) -> float:
    """PHM08 scoring function (Saxena et al. 2008): late predictions (d > 0) cost more."""
    d = pred - true
    return float(np.sum(np.where(d < 0, np.exp(-d / 13) - 1, np.exp(d / 10) - 1)))


def scores(pred: np.ndarray, true_raw: np.ndarray) -> dict[str, float]:
    capped = np.minimum(true_raw, RUL_CAP)
    return {
        "rmse": round(rmse(pred, capped), 2),
        "nasa_score": round(nasa_score(pred, capped), 1),
        "rmse_uncapped_truth": round(rmse(pred, true_raw), 2),
        "mae": round(float(np.mean(np.abs(pred - capped))), 2),
    }


# ---------------------------------------------------------------- run


def split_units(units: np.ndarray, seed: int) -> set[float]:
    ids = sorted(np.unique(units).tolist())
    random.Random(seed).shuffle(ids)  # noqa: S311 - reproducible split, not crypto
    return set(ids[: max(1, len(ids) // 5)])


def run_subset(subset: str, data_dir: Path, seed: int = 7) -> dict[str, Any]:
    ds = load(subset, data_dir)
    norm = Normaliser.fit(ds.train, REGIMES[subset])
    x, idx = featurise(ds.train, norm, last_only=False)
    y = train_targets(ds.train)[idx]
    x_test, _ = featurise(ds.test, norm, last_only=True)
    sensors = [f"s{i + 1}" for i in norm.keep]

    # Pick the number of trees on held-out ENGINES (never rows of the same engine), then refit.
    held = split_units(ds.train[idx, 0], seed)
    val = np.isin(ds.train[idx, 0], list(held))
    params = {**LGB_PARAMS, "seed": seed}
    probe = lgb.train(
        params,
        lgb.Dataset(x[~val], y[~val]),
        num_boost_round=3000,
        valid_sets=[lgb.Dataset(x[val], y[val])],
        callbacks=[lgb.early_stopping(100, verbose=False)],
    )
    rounds = probe.best_iteration
    model = lgb.train(params, lgb.Dataset(x, y, feature_name=feature_names(sensors)), rounds)
    pred = np.clip(model.predict(x_test), 0, RUL_CAP)

    ridge = Ridge(alpha=1.0).fit(x, y)
    naive = np.full(len(ds.test_rul), float(y.mean()))

    importance = model.feature_importance("gain")
    top = np.argsort(importance)[::-1][:5]
    return {
        "subset": subset,
        "train_engines": len(np.unique(ds.train[:, 0])),
        "test_engines": len(ds.test_rul),
        "regimes": REGIMES[subset],
        "sensors_used": sensors,
        "trees": int(rounds),
        "lightgbm": scores(np.asarray(pred), ds.test_rul),
        "baseline_linear": scores(np.clip(ridge.predict(x_test), 0, RUL_CAP), ds.test_rul),
        "baseline_mean": scores(naive, ds.test_rul),
        "top_features": [model.feature_name()[i] for i in top],
    }


# Published results from Table 7 of Serradilla et al. 2020, "Deep learning models for predictive
# maintenance: a survey" (arXiv:2010.03207): RMSE then NASA score for FD001..FD004.
# Context only: papers differ in caps (115-135), windows and tuning.
PUBLISHED = [
    ("Babu et al. 2016, deep CNN", (18.4, 30.3, 19.8, 29.2), (1287, 13570, 1596, 7886)),
    ("Zheng et al. 2017, LSTM", (16.1, 24.5, 16.2, 28.2), (338, 4450, 852, 5550)),
    ("Li et al. 2018, CNN", (12.6, 22.4, 12.6, 23.3), (273, 10412, 284, 12466)),
    ("Ellefsen et al. 2019, RBM + LSTM", (12.6, 22.7, 12.1, 22.7), (231, 3366, 251, 2840)),
    ("Da Costa et al. 2019, LSTM + attention", (14.0, 17.7, 12.7, 20.2), (320, 2102, 223, 3100)),
]


def report(results: list[dict[str, Any]]) -> str:
    lines = [
        "# C-MAPSS benchmark (NASA turbofan engines)",
        "",
        "Generated by `make benchmark-cmapss` (`ml/src/ml_training/cmapss.py`); see ADR-017.",
        "Scored once on NASA's official test engines. RUL truth capped at 125 cycles, the usual",
        "convention. Lower is better for both RMSE (cycles) and the NASA score.",
        "",
        f"Our numbers are the mean over {len(SEEDS)} seeds (seeds change the held-out engines and",
        "LightGBM's sampling); the spread column shows how much a single run can move.",
        "",
        "| Subset | Regimes / faults | Our RMSE | Spread (min-max) | NASA score | "
        "Linear baseline RMSE | Predict-the-mean RMSE |",
        "|---|---|---|---|---|---|---|",
    ]
    faults = {"FD001": 1, "FD002": 1, "FD003": 2, "FD004": 2}
    for r in results:
        lines.append(
            f"| {r['subset']} | {r['regimes']} / {faults[r['subset']]} "
            f"| **{r['lightgbm']['rmse']}** | {r['rmse_min']}-{r['rmse_max']} "
            f"| {r['lightgbm']['nasa_score']} "
            f"| {r['baseline_linear']['rmse']} | {r['baseline_mean']['rmse']} |"
        )
    lines += [
        "",
        "## Published results for context",
        "",
        "RMSE (NASA score) per subset:",
        "",
        "| Model | FD001 | FD002 | FD003 | FD004 |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {name} | " + " | ".join(f"{r} ({sc})" for r, sc in zip(rm, nasa, strict=True)) + " |"
        for name, rm, nasa in PUBLISHED
    ]
    ours = " | ".join(
        f"**{r['lightgbm']['rmse']}** ({r['lightgbm']['nasa_score']})" for r in results
    )
    lines.append(f"| **This project, window features + LightGBM** | {ours} |")
    lines += [
        "",
        "Published values: Table 7 of Serradilla et al. 2020, *Deep learning models for predictive",
        "maintenance: a survey* (arXiv:2010.03207). Papers differ in caps (115-135) and set-up,",
        "so treat this as a rough yardstick, not a leaderboard.",
        "",
        "## Notes",
        "",
        "- Same recipe as our motor models: window features + LightGBM, no deep learning.",
        "- The survey covers work up to 2019; newer deep models report lower errors than the",
        "  table above, so this is 'competitive with published results', not 'state of the art'.",
        "- Most of the gain on FD002/FD004 comes from normalising each sensor per operating",
        "  regime, a well-known technique, not from the model itself.",
        "- Truth is capped at 125 like most papers. Against the uncapped truth the RMSE is higher,",
        "  mostly on FD002/FD004, where many test engines are young (`rmse_uncapped_truth` in",
        "  `results.json`).",
        "- C-MAPSS is itself simulated (NASA's engine model), but it is the field's shared",
        "  yardstick.",
        "- Citation: A. Saxena and K. Goebel (2008), *Turbofan Engine Degradation Simulation Data",
        "  Set*, NASA Ames Prognostics Data Repository.",
        "",
    ]
    return "\n".join(lines)


def run_seeds(subset: str, data_dir: Path) -> dict[str, Any]:
    """Run the subset once per seed; report the mean scores and the RMSE spread."""
    runs = [run_subset(subset, data_dir, seed) for seed in SEEDS]
    out = runs[0] | {"seeds": list(SEEDS), "trees": [r["trees"] for r in runs]}
    for key in ("lightgbm", "baseline_linear"):
        out[key] = {
            m: round(float(np.mean([r[key][m] for r in runs])), 2 if m != "nasa_score" else 1)
            for m in runs[0][key]
        }
    rmses = [r["lightgbm"]["rmse"] for r in runs]
    out["rmse_min"], out["rmse_max"] = min(rmses), max(rmses)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--subsets", nargs="+", default=list(SUBSETS), choices=SUBSETS)
    parser.add_argument("--data", type=Path, default=DATA_DIR)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    fetch(args.data)
    results = []
    for s in args.subsets:
        r = run_seeds(s, args.data)
        print(
            f"{s}: RMSE {r['lightgbm']['rmse']} ({r['rmse_min']}-{r['rmse_max']}), "
            f"linear {r['baseline_linear']['rmse']}, mean {r['baseline_mean']['rmse']}, "
            f"NASA score {r['lightgbm']['nasa_score']}"
        )
        results.append(r)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    (args.out / "README.md").write_text(report(results))
    print(f"wrote {args.out / 'README.md'}")


if __name__ == "__main__":
    main()
