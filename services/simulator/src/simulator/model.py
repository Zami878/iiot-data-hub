"""A simple physical model of an induction motor, with injectable faults.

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

**Faults** add an effect that grows from 0 to `severity` over `ramp_s` seconds:
- bearing_wear: vibration rises slowly, then sharply (quadratic), with slight heating.
- overheating:  a cooling failure; the temperature target climbs.
- imbalance:    vibration steps up and current wobbles.
- electrical:   a winding fault; current rises with spikes, speed drops, motor heats.

Randomness comes from a seeded `random.Random`, so the same seed always gives the same data,
which makes tests and demos reproducible.
"""

import random
from dataclasses import dataclass
from enum import StrEnum


class FaultType(StrEnum):
    BEARING_WEAR = "bearing_wear"
    OVERHEATING = "overheating"
    IMBALANCE = "imbalance"
    ELECTRICAL = "electrical"


@dataclass(frozen=True)
class Fault:
    type: FaultType
    severity: float  # 0 < severity <= 1; 1 means "at the point of failure" once fully ramped
    ramp_s: float  # seconds until the full severity is reached; 0 = immediate
    started_at_s: float  # model time when the fault was injected

    def effect(self, now_s: float) -> float:
        """How strong the fault is right now, from 0 to `severity`."""
        if self.ramp_s <= 0:
            return self.severity
        progress = min(max((now_s - self.started_at_s) / self.ramp_s, 0.0), 1.0)
        return self.severity * progress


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
        self.time_s = 0.0
        self.fault: Fault | None = None

    def inject(self, fault_type: FaultType, severity: float, ramp_s: float) -> Fault:
        if not 0 < severity <= 1:
            raise ValueError("severity must be in (0, 1]")
        if ramp_s < 0:
            raise ValueError("ramp_s must be >= 0")
        self.fault = Fault(fault_type, severity, ramp_s, started_at_s=self.time_s)
        return self.fault

    def clear_fault(self) -> None:
        self.fault = None

    def _fault_effects(self) -> tuple[float, float, float, float]:
        """Extra (temperature target, vibration, current, speed) caused by the active fault."""
        if self.fault is None:
            return 0.0, 0.0, 0.0, 0.0
        e = self.fault.effect(self.time_s)
        match self.fault.type:
            case FaultType.BEARING_WEAR:
                return 8.0 * e, 6.5 * e**2, 0.0, 0.0
            case FaultType.OVERHEATING:
                return 40.0 * e, 0.3 * e, 0.0, 0.0
            case FaultType.IMBALANCE:
                wobble = self._rng.gauss(0, 0.6 * e)
                return 3.0 * e, 3.5 * e, 0.8 * e + wobble, 0.0
            case FaultType.ELECTRICAL:
                spike = 4.0 * e if self._rng.random() < 0.1 * e else 0.0
                return 12.0 * e, 0.5 * e, 6.0 * e + spike, -20.0 * e

    def step(self, dt: float) -> Telemetry:
        p, g = self.params, self._rng.gauss
        self.time_s += dt
        extra_temp, extra_vib, extra_current, extra_speed = self._fault_effects()

        # Mean-reverting random walk for load, kept within physical limits.
        self.load_pct += 0.02 * (p.load_setpoint_pct - self.load_pct) * dt + g(0, 1.5) * dt**0.5
        self.load_pct = min(max(self.load_pct, 0.0), 110.0)

        # First-order lag: move a fraction dt/tau of the way towards the target temperature.
        target_c = p.ambient_c + p.temp_rise_per_load_pct * self.load_pct + extra_temp
        alpha = min(dt / p.thermal_time_constant_s, 1.0)
        self.temperature_c += alpha * (target_c - self.temperature_c)

        vibration = p.base_vibration_mm_s + 0.004 * self.load_pct + extra_vib + g(0, 0.08)
        current = p.no_load_current_a + p.current_per_load_pct * self.load_pct + extra_current
        speed = p.synchronous_rpm - p.slip_rpm_per_load_pct * self.load_pct + extra_speed
        return Telemetry(
            temperature_c=round(self.temperature_c + g(0, 0.1), 3),
            vibration_mm_s=round(max(vibration, 0.0), 3),
            current_a=round(current + g(0, 0.1), 3),
            speed_rpm=round(speed + g(0, 0.5), 1),
            load_pct=round(self.load_pct, 2),
        )


def build_motor(index: int, seed: int) -> MotorModel:
    """Motor number `index` with slightly different constants, reproducible from `seed`."""
    rng = random.Random(seed * 7919 + index)  # noqa: S311
    params = MotorParams(
        ambient_c=rng.uniform(22, 28),
        base_vibration_mm_s=rng.uniform(0.9, 1.5),
        load_setpoint_pct=rng.uniform(50, 80),
    )
    return MotorModel(params, seed=seed * 1000 + index)
