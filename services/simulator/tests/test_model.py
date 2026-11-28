import json
from datetime import UTC, datetime

from simulator.model import MotorModel, MotorParams, build_fleet
from simulator.payload import build_payload, topic_for


def run(motor: MotorModel, steps: int, dt: float = 1.0) -> list[dict[str, float]]:
    return [vars(motor.step(dt)) for _ in range(steps)]


def test_same_seed_gives_identical_data() -> None:
    a = run(MotorModel(MotorParams(), seed=7), 100)
    b = run(MotorModel(MotorParams(), seed=7), 100)
    assert a == b


def test_different_seeds_differ() -> None:
    assert run(MotorModel(MotorParams(), seed=1), 10) != run(MotorModel(MotorParams(), seed=2), 10)


def test_values_stay_physically_plausible_for_an_hour() -> None:
    for sample in run(MotorModel(MotorParams(), seed=3), 3600):
        assert 0 <= sample["load_pct"] <= 110
        assert 20 <= sample["temperature_c"] <= 80
        assert 0 <= sample["vibration_mm_s"] < 2.8  # ISO 10816 "good" zone for a healthy motor
        assert 1400 <= sample["speed_rpm"] <= 1500
        assert 3 <= sample["current_a"] <= 20


def test_temperature_lags_behind_a_load_change() -> None:
    motor = MotorModel(MotorParams(), seed=4)
    start = motor.temperature_c
    motor.load_pct = 100.0  # sudden full load
    after_one_second = motor.step(1.0).temperature_c
    assert after_one_second - start < 1.0  # no instant jump
    for _ in range(1800):  # 30 minutes = 3 thermal time constants
        motor.load_pct = 100.0
        motor.step(1.0)
    assert motor.temperature_c - start > 10.0  # but it does heat up


def test_more_load_means_more_current_and_less_speed() -> None:
    light, heavy = MotorModel(MotorParams(), seed=5), MotorModel(MotorParams(), seed=5)
    light.load_pct, heavy.load_pct = 30.0, 95.0
    light_t, heavy_t = light.step(0.001), heavy.step(0.001)
    assert heavy_t.current_a > light_t.current_a
    assert heavy_t.speed_rpm < light_t.speed_rpm


def test_fleet_has_named_distinct_motors() -> None:
    fleet = build_fleet(3, seed=42)
    assert list(fleet) == ["motor-1", "motor-2", "motor-3"]
    assert len({m.params for m in fleet.values()}) == 3


def test_payload_and_topic() -> None:
    telemetry = MotorModel(MotorParams(), seed=6).step(1.0)
    ts = datetime(2026, 11, 29, tzinfo=UTC)
    body = json.loads(build_payload("motor-1", ts, telemetry))
    assert body["device"] == "motor-1"
    assert body["ts"] == "2026-11-29T00:00:00+00:00"
    assert set(body) == {
        "device",
        "ts",
        "temperature_c",
        "vibration_mm_s",
        "current_a",
        "speed_rpm",
        "load_pct",
    }
    assert topic_for("motor-1") == "devices/motor-1/telemetry"
