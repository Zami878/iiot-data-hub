"""Image features for the defect classifier, shared by training and serving (ADR-015).

1. Estimate the clean surface with a large box blur and subtract it: the *residual* is ~0 on a good
   plate and large where something stands out (texture and lighting are mostly removed).
2. Pixels whose residual exceeds a threshold form the *anomaly map*. Only its largest connected
   region (pixels that touch, including diagonally) is kept: isolated noise pixels elsewhere would
   otherwise stretch the defect box across the whole image.
3. Describe that map: how strong (max/percentiles), how big (pixel count, bounding box), darker or
   brighter, and its SHAPE, which separates the classes:
   - elongation (principal axes ratio): scratches and cracks are long and thin, spots are round;
   - straightness (spread around the main axis): scratches are straight, cracks wander;
   - fill ratio (pixels / box area): spots fill their box, lines don't.
"""

import numpy as np

THRESHOLD = 18.0  # about 5x the residual noise of a clean plate
MIN_PIXELS = 6
FEATURE_NAMES = (
    "res_max",
    "res_p99",
    "res_p999",
    "res_std",
    "n_anomalous",
    "dark_fraction",
    "box_w",
    "box_h",
    "fill_ratio",
    "elongation",
    "straightness",
    "axis_length",
    "minor_axis",
)


def box_blur(img: np.ndarray, k: int = 15) -> np.ndarray:
    """Mean over a k x k window via an integral image (fast, no extra library)."""
    pad = k // 2
    padded = np.pad(img.astype(float), pad, mode="reflect")
    integral = padded.cumsum(0).cumsum(1)
    integral = np.pad(integral, ((1, 0), (1, 0)))
    total = integral[k:, k:] - integral[:-k, k:] - integral[k:, :-k] + integral[:-k, :-k]
    result: np.ndarray = total / (k * k)
    return result


def anomaly_map(img: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    residual = img.astype(float) - box_blur(img)
    return residual, np.abs(residual) > THRESHOLD


def largest_region(mask: np.ndarray) -> np.ndarray:
    """The biggest 8-connected group of True pixels (flood fill; masks have few hundred pixels)."""
    remaining = set(zip(*np.nonzero(mask), strict=True))
    best: list[tuple[int, int]] = []
    while remaining:
        stack = [remaining.pop()]
        region = []
        while stack:
            y, x = stack.pop()
            region.append((y, x))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    neighbour = (y + dy, x + dx)
                    if neighbour in remaining:
                        remaining.remove(neighbour)
                        stack.append(neighbour)
        if len(region) > len(best):
            best = region
    out = np.zeros_like(mask)
    if best:
        ys, xs = zip(*best, strict=True)
        out[list(ys), list(xs)] = True
    return out


def bbox_of(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    ys, xs = np.nonzero(mask)
    if len(xs) < MIN_PIXELS:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def extract(img: np.ndarray) -> tuple[list[float], tuple[int, int, int, int] | None]:
    residual, raw_mask = anomaly_map(img)
    magnitude = np.abs(residual)
    mask = largest_region(raw_mask)
    ys, xs = np.nonzero(mask)
    n = len(xs)
    base = [
        float(magnitude.max()),
        float(np.percentile(magnitude, 99)),
        float(np.percentile(magnitude, 99.9)),
        float(residual.std()),
        float(n),
    ]
    if n < MIN_PIXELS:
        return base + [0.0] * (len(FEATURE_NAMES) - len(base)), None
    dark = float(np.mean(residual[mask] < 0))
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())
    w, h = x1 - x0 + 1, y1 - y0 + 1
    coords = np.stack([xs, ys]).astype(float)
    coords -= coords.mean(axis=1, keepdims=True)
    eigvals = np.sort(np.linalg.eigvalsh(np.cov(coords) + np.eye(2) * 1e-6))[::-1]
    major, minor = float(np.sqrt(eigvals[0])), float(np.sqrt(eigvals[1]))
    # straightness: how far the farthest pixel strays from the main axis (cracks wander)
    _, vecs = np.linalg.eigh(np.cov(coords) + np.eye(2) * 1e-6)
    normal = vecs[:, 0]  # direction of the smallest spread
    deviation = float(np.abs(normal @ coords).max())
    return [
        *base,
        dark,
        float(w),
        float(h),
        float(n / (w * h)),
        major / max(minor, 1e-3),
        deviation,
        major,
        minor,
    ], (x0, y0, x1, y1)
