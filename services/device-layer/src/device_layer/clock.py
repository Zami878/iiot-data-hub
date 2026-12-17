"""Correct timestamps from devices whose clock runs ahead.

Devices that speak MQTT send their own timestamps. A device without time sync (a PLC with no NTP,
for example) can run minutes or hours fast. Its readings would then be stored "in the future",
and queries, which ignore rows more than MAX_CLOCK_SKEW_S ahead (iiot_common.storage), would hide
a live and possibly failing machine. So at the edge, before anything is stored, a reading stamped
more than MAX_CLOCK_SKEW_S ahead gets its arrival time instead. It is counted, and each such
device is logged once, so someone can fix its clock.

Readings in the past are left alone: late data is normal (buffered after an outage) and is
handled downstream.
"""

import logging
from datetime import datetime, timedelta

from iiot_common.reading import Reading
from iiot_common.storage import MAX_CLOCK_SKEW_S

log = logging.getLogger("device_layer.clock")
MAX_SKEW = timedelta(seconds=MAX_CLOCK_SKEW_S)


class ClockGuard:
    def __init__(self) -> None:
        self.corrected = 0
        self.skewed_devices: set[str] = set()

    def correct(self, readings: list[Reading], now: datetime) -> list[Reading]:
        out: list[Reading] = []
        for r in readings:
            if r.ts - now > MAX_SKEW:
                if r.device_id not in self.skewed_devices:
                    self.skewed_devices.add(r.device_id)
                    log.warning(
                        "device clock is ahead; using arrival time",
                        extra={"device_id": r.device_id, "ahead_s": (r.ts - now).total_seconds()},
                    )
                self.corrected += 1
                r = r.model_copy(update={"ts": now})
            out.append(r)
        return out
