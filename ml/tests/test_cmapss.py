"""C-MAPSS benchmark logic on tiny hand-made data (no download needed)."""

import numpy as np
import pytest

from ml_training.cmapss import (
    Normaliser,
    featurise,
    nasa_score,
    rmse,
    slope,
    split_units,
    train_targets,
)


def engine(unit: int, cycles: int, regime: float = 0.0, wear: float = 1.0) -> np.ndarray:
    """Rows like the real files: unit, cycle, 3 settings, 21 sensors (sensor 1 constant)."""
    rng = np.random.default_rng(unit)
    t = np.arange(1, cycles + 1, dtype=float)
    settings = np.tile([regime, 0.0, 100.0], (cycles, 1))
    sensors = rng.normal(0, 0.1, (cycles, 21)) + 50 * regime + wear * t[:, None] / cycles
    sensors[:, 0] = 518.67  # never changes, like sensor 1 in FD001
    return np.column_stack([np.full(cycles, unit), t, settings, sensors])


def test_targets_count_down_to_failure_and_are_capped() -> None:
    data = np.vstack([engine(1, 200), engine(2, 50)])
    y = train_targets(data, cap=125)
    first = y[data[:, 0] == 1]
    assert first[0] == 125  # 199 cycles left, capped
    assert first[-1] == 0  # last training cycle is the failure
    assert list(y[data[:, 0] == 2][:3]) == [49, 48, 47]


def test_normaliser_drops_constant_sensors_and_removes_regime_offsets() -> None:
    train = np.vstack([engine(u, 60, regime=float(u % 2)) for u in range(1, 9)])
    norm = Normaliser.fit(train, n_regimes=2)
    assert 0 not in norm.keep  # sensor 1 is constant
    z = norm.transform(train)
    # Without per-regime scaling the two regimes would sit 50 apart; now both are near 0.
    for r in (0.0, 1.0):
        assert abs(z[train[:, 2] == r].mean()) < 0.1


def test_features_one_row_per_cycle_for_training_and_one_per_engine_for_test() -> None:
    data = np.vstack([engine(1, 40), engine(2, 10)])
    norm = Normaliser.fit(data, n_regimes=1)
    x, _ = featurise(data, norm, last_only=False)
    assert x.shape == (50, 4 * len(norm.keep) + 1)
    x_last, idx_last = featurise(data, norm, last_only=True)
    assert x_last.shape[0] == 2
    assert list(data[idx_last, 1]) == [40, 10]  # features taken at each engine's last cycle
    assert x_last[0, -1] == 40  # age feature


def test_features_only_look_backwards() -> None:
    """The features at cycle t must not change when later cycles are appended (no peeking)."""
    full = engine(1, 80)
    norm = Normaliser.fit(full, n_regimes=1)
    x_full, _ = featurise(full, norm, last_only=False)
    x_cut, _ = featurise(full[:50], norm, last_only=True)
    assert np.allclose(x_full[49], x_cut[0])


def test_slope() -> None:
    y = np.column_stack([np.arange(10.0) * 2, np.full(10, 3.0)])
    assert np.allclose(slope(y), [2.0, 0.0])
    assert np.allclose(slope(y[:1]), [0.0, 0.0])


def test_scores() -> None:
    true = np.array([10.0, 20.0])
    assert rmse(true, true) == 0
    assert nasa_score(true, true) == 0
    # Predicting 10 cycles too late costs more than 10 cycles too early.
    assert nasa_score(true + 10, true) > nasa_score(true - 10, true)
    assert nasa_score(np.array([20.0]), np.array([10.0])) == pytest.approx(np.e - 1)


def test_split_holds_out_whole_engines_reproducibly() -> None:
    units = np.repeat(np.arange(1, 11, dtype=float), 5)
    held = split_units(units, seed=7)
    assert len(held) == 2
    assert held == split_units(units, seed=7)
