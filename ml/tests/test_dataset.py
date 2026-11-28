import random

from ml_training.dataset import Row, episode, generate
from ml_training.train import split_by_episode

from iiot_common.features import FEATURE_NAMES


def test_generation_is_reproducible() -> None:
    assert generate(2, seed=5) == generate(2, seed=5)


def test_fault_episode_labels_are_consistent() -> None:
    rng = random.Random(1)
    rows: list[Row] = []
    while not any(r.fault_class != "none" for r in rows):  # find an episode with a fault
        rows = episode(0, rng)
    faulty = [r for r in rows if r.fault_class != "none"]
    assert len({r.fault_class for r in faulty}) == 1  # one fault type per episode
    assert all(len(r.features) == len(FEATURE_NAMES) for r in rows)
    ruls = [r.rul_hours for r in faulty if r.rul_hours is not None]
    assert ruls == sorted(ruls, reverse=True)  # time to failure only goes down
    levels = [r.severity_level for r in faulty]
    assert levels == sorted(levels)  # severity only goes up
    assert all(r.rul_hours is None for r in rows if r.fault_class == "none")


def test_split_never_shares_an_episode() -> None:
    rows = generate(10, seed=3)
    train, test = split_by_episode(rows, seed=3)
    assert {r.episode for r in train}.isdisjoint({r.episode for r in test})
    assert train and test
