"""The simulator's *device-native* MQTT message.

Real MQTT sensors publish in their own format, not ours. The simulator does the same:
one JSON message per motor per sample with vendor-style field names (`temperature_c`, ...).
Turning this into canonical `Reading`s is the Device Layer's job (normalisation).
"""

import json
from dataclasses import asdict
from datetime import datetime

from simulator.model import Telemetry

TOPIC_TEMPLATE = "devices/{device_id}/telemetry"


def topic_for(device_id: str) -> str:
    return TOPIC_TEMPLATE.format(device_id=device_id)


def build_payload(device_id: str, ts: datetime, telemetry: Telemetry) -> bytes:
    body = {"device": device_id, "ts": ts.isoformat(), **asdict(telemetry)}
    return json.dumps(body).encode()
