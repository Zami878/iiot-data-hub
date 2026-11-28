"""Generate labelled training data by running the simulator's motor physics offline.

An *episode* is one motor's life story: some healthy running, then (in most episodes) a fault
that ramps up from nothing to failure over `ramp_s` seconds, then a little time past failure.
We step the model at 1 Hz, much faster than real time, and every 10 s summarise the last 60 s
with the SAME feature functions the live feature service uses (iiot_common.features).

Labels per window:
- fault_class:    the injected fault type once its effect is noticeable (> 0.05), else "none"
- severity_level: the fault's effect level at the window end (0..1)
- rul_hours:      time from the window end until the fault reaches full effect ("failure")

Episodes are kept together (episode id per row) so evaluation can split by episode: windows of
one run never appear in both training and test data.
"""

import math
import random
from dataclasses import dataclass

from iiot_common.features import FEATURE_NAMES, metric_features
from iiot_common.reading import Metric
from simulator.model import FaultType, Telemetry, build_motor

FIELDS: dict[Metric, str] = {
    Metric.TEMPERATURE: "temperature_c",
    Metric.VIBRATION: "vibration_mm_s",
    Metric.CURRENT: "current_a",
    Metric.SPEED: "speed_rpm",
    Metric.LOAD: "load_pct",
}
WINDOW_S = 60
HOP_S = 10
NOTICEABLE = 0.05  # below this effect a fault is indistinguishable from noise: label it "none"


@dataclass(frozen=True)
class Row:
    episode: int
    features: list[float]  # in FEATURE_NAMES order
    fault_class: str
    severity_level: float
    rul_hours: float | None


def window_features(samples: list[Telemetry]) -> list[float]:
    """Features of the last WINDOW_S samples, times relative to the window start (as live)."""
    window = samples[-WINDOW_S:]
    times = [float(i + 1) for i in range(len(window))]  # seconds since window start: 1..60
    out: dict[str, float] = {}
    for metric, field in FIELDS.items():
        out.update(metric_features(metric, times, [getattr(s, field) for s in window]))
    return [out[name] for name in FEATURE_NAMES]


def episode(episode_id: int, rng: random.Random) -> list[Row]:
    motor = build_motor(index=rng.randint(1, 50), seed=rng.randint(0, 10**6))
    healthy_s = rng.randint(300, 1200)
    fault: FaultType | None = None if rng.random() < 0.25 else rng.choice(list(FaultType))
    ramp_s = 0.0
    if fault is not None:
        ramp_s = math.exp(rng.uniform(math.log(120), math.log(6 * 3600)))  # 2 min .. 6 h
    total_s = healthy_s + (int(ramp_s) + rng.randint(60, 600) if fault else rng.randint(600, 1800))

    rows: list[Row] = []
    samples: list[Telemetry] = []
    for second in range(1, total_s + 1):
        if fault is not None and second == healthy_s:
            motor.inject(fault, severity=1.0, ramp_s=ramp_s)
        samples.append(motor.step(1.0))
        if len(samples) > WINDOW_S:
            del samples[0]
        if second < WINDOW_S or second % HOP_S:
            continue
        effect = motor.fault.effect(motor.time_s) if motor.fault else 0.0
        active = motor.fault is not None and effect > NOTICEABLE
        rul = None
        if active:
            rul = max(motor.fault.started_at_s + motor.fault.ramp_s - motor.time_s, 0.0) / 3600  # type: ignore[union-attr]
        rows.append(
            Row(
                episode=episode_id,
                features=window_features(samples),
                fault_class=motor.fault.type.value if active else "none",  # type: ignore[union-attr]
                severity_level=round(effect, 4),
                rul_hours=rul,
            )
        )
    return rows


def generate(episodes: int, seed: int) -> list[Row]:
    rng = random.Random(seed)  # noqa: S311 - reproducible simulation, not cryptography
    rows: list[Row] = []
    for i in range(episodes):
        rows.extend(episode(i, rng))
    return rows
