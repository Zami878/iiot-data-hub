"""Turn the stream of predictions into alert *episodes* for the Alerts page.

The model predicts every 10 s per motor, and at low severity it can flicker
(fault, no fault, fault...). Listing every change would bury real alerts in noise,
so consecutive fault predictions are grouped into one episode:

- predictions with a fault less than `MERGE_GAP_S` apart belong to the same episode;
- an episode that never got past low severity and lasted under `MIN_LOW_S` is a blip
  and is dropped;
- an episode is ongoing if its last fault prediction is recent.
"""

from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel

MERGE_GAP_S = 60.0  # a fault that returns within a minute continues the same episode
MIN_LOW_S = 60.0  # a low-severity episode shorter than this is noise
ONGOING_S = 30.0  # last fault prediction this recent: still active
SEVERITY_RANK = {"none": 0, "low": 1, "medium": 2, "high": 3}


class AlertEpisode(BaseModel):
    device_id: str
    fault_class: str
    peak_severity: str
    min_health: float
    started: datetime
    last_seen: datetime
    ongoing: bool
    predictions: int


def _episode(rows: list[dict[str, Any]], now: datetime) -> AlertEpisode:
    peak = max((r["severity"] for r in rows), key=lambda s: SEVERITY_RANK.get(s, 0))
    fault = Counter(r["fault_class"] for r in rows).most_common(1)[0][0]
    last = rows[-1]["ts"]
    return AlertEpisode(
        device_id=rows[0]["device_id"],
        fault_class=fault,
        peak_severity=peak,
        min_health=min(r["health_score"] for r in rows),
        started=rows[0]["ts"],
        last_seen=last,
        ongoing=(now - last) <= timedelta(seconds=ONGOING_S),
        predictions=len(rows),
    )


def _is_blip(episode: AlertEpisode) -> bool:
    short = (episode.last_seen - episode.started).total_seconds() < MIN_LOW_S
    return SEVERITY_RANK.get(episode.peak_severity, 0) <= 1 and short and not episode.ongoing


def alert_episodes(rows: Iterable[dict[str, Any]], now: datetime) -> list[AlertEpisode]:
    """Fault predictions (each with device_id, ts, fault_class, severity, health_score),
    in any order -> episodes, newest first."""
    by_device: dict[str, list[dict[str, Any]]] = {}
    for row in sorted(rows, key=lambda r: (r["device_id"], r["ts"])):
        by_device.setdefault(row["device_id"], []).append(row)

    episodes: list[AlertEpisode] = []
    for device_rows in by_device.values():
        current = [device_rows[0]]
        for row in device_rows[1:]:
            if (row["ts"] - current[-1]["ts"]).total_seconds() > MERGE_GAP_S:
                episodes.append(_episode(current, now))
                current = []
            current.append(row)
        episodes.append(_episode(current, now))

    kept = [e for e in episodes if not _is_blip(e)]
    return sorted(kept, key=lambda e: e.started, reverse=True)
