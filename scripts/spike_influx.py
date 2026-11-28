"""ADR-005 verification spike: can InfluxDB 3 Core answer a 7-day query?

Writes 7 days of back-dated readings (3 motors x 5 metrics, one point every 10 s),
then runs a 7-day hourly-average query and a latest-value query, printing row counts
and timings. Run against a throwaway server, see docs/adr/005-time-series-database.md.

Usage: uv run python scripts/spike_influx.py <url> <token>
"""

import asyncio
import math
import sys
import time
from datetime import UTC, datetime, timedelta

from iiot_common.reading import METRIC_UNITS, Metric, Reading, SourceProtocol
from iiot_common.storage import InfluxStore

DAYS = 7
STEP_S = 10
MOTORS = ["motor-1", "motor-2", "motor-3"]
BATCH = 5_000


def readings(start: datetime, end: datetime) -> list[Reading]:
    out: list[Reading] = []
    ts = start
    while ts < end:
        for i, motor in enumerate(MOTORS):
            for j, metric in enumerate(Metric):
                value = 50 + 10 * math.sin(ts.timestamp() / 3600 + i + j)
                out.append(
                    Reading(
                        device_id=motor,
                        metric=metric,
                        value=value,
                        unit=METRIC_UNITS[metric],
                        ts=ts,
                        source_protocol=SourceProtocol.MQTT,
                    )
                )
        ts += timedelta(seconds=STEP_S)
    return out


async def main(url: str, token: str) -> None:
    end = datetime.now(UTC).replace(microsecond=0)
    start = end - timedelta(days=DAYS)
    points = readings(start, end)
    async with InfluxStore(url, token, "spike", timeout_s=60) as store:
        if not await store.ping():
            raise SystemExit("server not healthy or token rejected")
        t0 = time.perf_counter()
        for k in range(0, len(points), BATCH):
            await store.write_readings(points[k : k + BATCH])
        print(f"wrote {len(points):,} points in {time.perf_counter() - t0:.1f}s")

        t0 = time.perf_counter()
        rows = await store.query(
            "SELECT date_bin(INTERVAL '1 hour', time) AS hour, device_id, metric, "
            "avg(value) AS avg FROM readings WHERE time > now() - INTERVAL '8 days' "
            "GROUP BY hour, device_id, metric ORDER BY hour"
        )
        hours = {r["hour"] for r in rows}
        print(
            f"7-day hourly average: {len(rows):,} rows, {len(hours)} distinct hours, "
            f"{time.perf_counter() - t0:.2f}s (expect about {DAYS * 24} hours)"
        )

        t0 = time.perf_counter()
        latest = await store.latest_readings("motor-1", lookback_s=300)
        print(f"latest for motor-1: {len(latest)} metrics, {time.perf_counter() - t0:.3f}s")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
