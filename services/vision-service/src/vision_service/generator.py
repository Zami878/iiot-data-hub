"""Synthetic product images: machined metal plates, some with defects (ADR-015).

Each image is 128 x 128 grayscale. A plate has a brushed texture (horizontal streaks), uneven
lighting and sensor noise. Defects are drawn on top, and their true class and bounding box are
returned with the image, so every label is correct by construction:

- scratch: a thin, long, almost straight line, brighter or darker than the surface
- spot:    a small round pit or stain, clearly darker
- crack:   a thin dark line that wanders (jagged), shorter than a scratch
"""

import math
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal, cast

import numpy as np

SIZE = 128
DefectClass = Literal["ok", "scratch", "spot", "crack"]
CLASSES: tuple[DefectClass, ...] = ("ok", "scratch", "spot", "crack")


@dataclass(frozen=True)
class Sample:
    image: np.ndarray  # uint8, (SIZE, SIZE)
    label: DefectClass
    bbox: tuple[int, int, int, int] | None  # x0, y0, x1, y1 (inclusive) of the defect


def _plate(rng: np.random.Generator) -> np.ndarray:
    base = rng.uniform(120, 165)
    streaks = rng.normal(0, rng.uniform(2, 5), size=(SIZE, 1)) * np.ones((1, SIZE))  # brushed rows
    streaks += rng.normal(0, 1.5, size=(SIZE, SIZE))
    angle = rng.uniform(0, 2 * math.pi)
    yy, xx = np.mgrid[0:SIZE, 0:SIZE] / SIZE
    light = rng.uniform(5, 20) * (math.cos(angle) * xx + math.sin(angle) * yy)  # uneven lighting
    noise = rng.normal(0, 3.5, size=(SIZE, SIZE))
    plate: np.ndarray = base + streaks + light + noise
    return plate


def _draw_line(
    img: np.ndarray, points: list[tuple[float, float]], delta: float, width: float
) -> list[tuple[int, int]]:
    touched = []
    for (x0, y0), (x1, y1) in pairwise(points):
        steps = int(max(abs(x1 - x0), abs(y1 - y0)) * 2) + 1
        for t in np.linspace(0, 1, steps):
            cx, cy = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            for dy in range(-1, 2):
                for dx in range(-1, 2):
                    px, py = round(cx + dx), round(cy + dy)
                    if 0 <= px < SIZE and 0 <= py < SIZE:
                        weight = max(0.0, 1 - math.hypot(px - cx, py - cy) / width)
                        if weight > 0:
                            img[py, px] += delta * weight
                            touched.append((px, py))
    return touched


def _scratch(img: np.ndarray, rng: np.random.Generator) -> list[tuple[int, int]]:
    length = rng.uniform(45, 100)
    angle = rng.uniform(0, math.pi)
    cx, cy = rng.uniform(30, SIZE - 30, size=2)
    dx, dy = math.cos(angle) * length / 2, math.sin(angle) * length / 2
    delta = rng.choice([-1, 1]) * rng.uniform(35, 60)
    return _draw_line(
        img, [(cx - dx, cy - dy), (cx + dx, cy + dy)], delta, width=rng.uniform(1.0, 1.8)
    )


def _spot(img: np.ndarray, rng: np.random.Generator) -> list[tuple[int, int]]:
    r = rng.uniform(3, 8)
    cx, cy = rng.uniform(15, SIZE - 15, size=2)
    yy, xx = np.mgrid[0:SIZE, 0:SIZE]
    dist = np.hypot(xx - cx, yy - cy)
    mask = np.clip(1 - (dist - r * 0.6) / (r * 0.6), 0, 1)
    img -= rng.uniform(40, 75) * mask
    ys, xs = np.nonzero(mask > 0.2)
    return list(zip(xs.tolist(), ys.tolist(), strict=True))


def _crack(img: np.ndarray, rng: np.random.Generator) -> list[tuple[int, int]]:
    x, y = rng.uniform(25, SIZE - 25, size=2)
    heading = rng.uniform(0, 2 * math.pi)
    points = [(x, y)]
    for _ in range(int(rng.uniform(8, 14))):
        heading += rng.normal(0, 0.7)  # wanders: that's what makes it a crack, not a scratch
        step = rng.uniform(3, 6)
        x = float(np.clip(x + math.cos(heading) * step, 2, SIZE - 3))
        y = float(np.clip(y + math.sin(heading) * step, 2, SIZE - 3))
        points.append((x, y))
    return _draw_line(img, points, -rng.uniform(50, 80), width=1.1)


DRAW = {"scratch": _scratch, "spot": _spot, "crack": _crack}


def generate(
    rng: np.random.Generator, label: DefectClass | None = None, defect_rate: float = 0.1
) -> Sample:
    """One part image. `label` forces a class; else defective with probability `defect_rate`."""
    chosen: DefectClass
    if label is not None:
        chosen = label
    elif rng.random() >= defect_rate:
        chosen = "ok"
    else:
        chosen = cast(DefectClass, str(rng.choice(["scratch", "spot", "crack"])))
    img = _plate(rng)
    bbox = None
    if chosen != "ok":
        touched = DRAW[chosen](img, rng)
        xs, ys = zip(*touched, strict=True)
        bbox = (min(xs), min(ys), max(xs), max(ys))
    return Sample(np.clip(img, 0, 255).astype(np.uint8), chosen, bbox)
