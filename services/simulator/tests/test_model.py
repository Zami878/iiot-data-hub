import json
from datetime import UTC, datetime

import pytest

from simulator.model import FaultType, MotorModel, MotorParams, build_motor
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


def test_motors_built_from_the_same_seed_differ_by_index() -> None:
    assert build_motor(1, seed=42).params != build_motor(2, seed=42).params
    assert build_motor(1, seed=42).params == build_motor(1, seed=42).params


def settle(motor: MotorModel, seconds: int) -> dict[str, float]:
    """Run for `seconds` and return the average of the last minute, to smooth out noise."""
    samples = run(motor, seconds)[-60:]
    return {k: sum(s[k] for s in samples) / len(samples) for k in samples[0]}


def test_bearing_wear_ramps_vibration_into_the_damage_zone() -> None:
    motor = MotorModel(MotorParams(), seed=8)
    healthy = settle(motor, 120)["vibration_mm_s"]
    motor.inject(FaultType.BEARING_WEAR, severity=1.0, ramp_s=600)
    halfway = settle(motor, 300)["vibration_mm_s"]
    full = settle(motor, 600)["vibration_mm_s"]
    assert healthy < 2.8  # ISO 10816 "good"
    assert healthy < halfway < full
    assert full > 7.1  # ISO 10816 "damage" zone
    # quadratic: the second half of the ramp adds more than the first half
    assert full - halfway > halfway - healthy


def test_overheating_raises_temperature() -> None:
    motor = MotorModel(MotorParams(), seed=9)
    before = settle(motor, 120)["temperature_c"]
    motor.inject(FaultType.OVERHEATING, severity=1.0, ramp_s=0)
    after = settle(motor, 1800)["temperature_c"]
    assert after - before > 25


def test_electrical_fault_raises_current_and_lowers_speed() -> None:
    motor = MotorModel(MotorParams(), seed=10)
    before = settle(motor, 120)
    motor.inject(FaultType.ELECTRICAL, severity=1.0, ramp_s=0)
    after = settle(motor, 120)
    assert after["current_a"] - before["current_a"] > 4
    assert before["speed_rpm"] - after["speed_rpm"] > 10


def test_clearing_a_fault_restores_healthy_vibration() -> None:
    motor = MotorModel(MotorParams(), seed=11)
    motor.inject(FaultType.IMBALANCE, severity=1.0, ramp_s=0)
    assert settle(motor, 120)["vibration_mm_s"] > 4
    motor.clear_fault()
    assert settle(motor, 120)["vibration_mm_s"] < 2.8


@pytest.mark.parametrize(("severity", "ramp_s"), [(0.0, 10), (1.5, 10), (0.5, -1)])
def test_invalid_fault_parameters_are_rejected(severity: float, ramp_s: float) -> None:
    with pytest.raises(ValueError, match="must be"):
        MotorModel(MotorParams(), seed=1).inject(FaultType.OVERHEATING, severity, ramp_s)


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
