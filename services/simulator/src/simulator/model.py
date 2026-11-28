"""A simple physical model of a healthy induction motor.

Each call to `step(dt)` advances time by `dt` seconds and returns the five sensor values.
The physics is deliberately simple, but the relationships are real:

- **Load** (percent of rated torque) wanders slowly, pulled back towards a setpoint
  (a "mean-reverting random walk"), like a conveyor whose material flow varies.
- **Current** rises roughly linearly with load (no-load current plus a load share).
- **Speed** drops slightly as load rises ("slip": an induction motor runs a little below
  its synchronous speed, more so under load).
- **Temperature** doesn't jump with load; it moves gradually towards a target with a
  time constant of minutes ("first-order thermal lag"), like a real motor warming up.
- **Vibration** (RMS velocity, mm/s) stays in the "good" zone of ISO 10816 for a healthy motor.

Randomness comes from a seeded `random.Random`, so the same seed always gives the same data,
which makes tests and demos reproducible. Degradation and faults arrive in M1.
"""

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class MotorParams:
    """Per-motor constants. Small per-motor differences make each motor look distinct."""

    ambient_c: float = 25.0
    temp_rise_per_load_pct: float = 0.45  # degC above ambient per % load, at steady state
    thermal_time_constant_s: float = 600.0
    no_load_current_a: float = 4.0
    current_per_load_pct: float = 0.12
    synchronous_rpm: float = 1500.0  # 4-pole motor on 50 Hz mains
    slip_rpm_per_load_pct: float = 0.4
    base_vibration_mm_s: float = 1.2
    load_setpoint_pct: float = 65.0


@dataclass(frozen=True)
class Telemetry:
    temperature_c: float
    vibration_mm_s: float
    current_a: float
    speed_rpm: float
    load_pct: float


class MotorModel:
    def __init__(self, params: MotorParams, seed: int) -> None:
        self.params = params
        self._rng = random.Random(seed)  # noqa: S311 - simulation noise, not cryptography
        self.load_pct = params.load_setpoint_pct
        # Start at thermal equilibrium so the first minutes aren't a warm-up ramp.
        self.temperature_c = params.ambient_c + params.temp_rise_per_load_pct * self.load_pct

    def step(self, dt: float) -> Telemetry:
        p, g = self.params, self._rng.gauss

        # Mean-reverting random walk for load, kept within physical limits.
        self.load_pct += 0.02 * (p.load_setpoint_pct - self.load_pct) * dt + g(0, 1.5) * dt**0.5
        self.load_pct = min(max(self.load_pct, 0.0), 110.0)

        # First-order lag: move a fraction dt/tau of the way towards the target temperature.
        target_c = p.ambient_c + p.temp_rise_per_load_pct * self.load_pct
        alpha = min(dt / p.thermal_time_constant_s, 1.0)
        self.temperature_c += alpha * (target_c - self.temperature_c)

        vibration = p.base_vibration_mm_s + 0.004 * self.load_pct + g(0, 0.08)
        current = p.no_load_current_a + p.current_per_load_pct * self.load_pct + g(0, 0.1)
        speed = p.synchronous_rpm - p.slip_rpm_per_load_pct * self.load_pct + g(0, 0.5)
        return Telemetry(
            temperature_c=round(self.temperature_c + g(0, 0.1), 3),
            vibration_mm_s=round(max(vibration, 0.0), 3),
            current_a=round(current, 3),
            speed_rpm=round(speed, 1),
            load_pct=round(self.load_pct, 2),
        )


def build_fleet(count: int, seed: int) -> dict[str, MotorModel]:
    """`count` motors named motor-1..motor-N, each with slightly different constants."""
    rng = random.Random(seed)  # noqa: S311
    fleet: dict[str, MotorModel] = {}
    for i in range(1, count + 1):
        params = MotorParams(
            ambient_c=rng.uniform(22, 28),
            base_vibration_mm_s=rng.uniform(0.9, 1.5),
            load_setpoint_pct=rng.uniform(50, 80),
        )
        fleet[f"motor-{i}"] = MotorModel(params, seed=seed * 1000 + i)
    return fleet
