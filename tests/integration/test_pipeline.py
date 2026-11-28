"""End-to-end checks against the running stack (`make up`, then `make test-integration`).

They prove the M0 acceptance criteria with real containers: data flows from the simulator
through Mosquitto and the Device Layer into InfluxDB and out of the API, and the broker
enforces logins and topic permissions.

Credentials come from the environment, loaded from .env by `uv run --env-file .env`.
"""

import asyncio
import json
import os
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import aiomqtt
import httpx
import pytest

pytestmark = pytest.mark.integration

API = "http://127.0.0.1:8000"
DEVICE_LAYER = "http://127.0.0.1:8001"
BROKER = ("127.0.0.1", 1883)
METRICS = {"temperature", "vibration", "current", "speed", "load"}


def eventually(check: Any, timeout_s: float = 20.0, interval_s: float = 0.5) -> Any:
    """Retry `check` until it returns a truthy value: the stack is asynchronous."""
    deadline = time.monotonic() + timeout_s
    last: Any = None
    while time.monotonic() < deadline:
        try:
            last = check()
            if last:
                return last
        except (httpx.HTTPError, AssertionError, KeyError) as exc:
            last = exc
        time.sleep(interval_s)
    pytest.fail(f"condition not met within {timeout_s}s, last result: {last!r}")


def get(path: str) -> httpx.Response:
    return httpx.get(API + path, timeout=5)


def telemetry(device: str, load: float) -> bytes:
    return json.dumps(
        {
            "device": device,
            "ts": datetime.now(UTC).isoformat(),
            "temperature_c": 50.0,
            "vibration_mm_s": 1.5,
            "current_a": 11.0,
            "speed_rpm": 1475.0,
            "load_pct": load,
        }
    ).encode()


async def publish(username: str, password: str, topic: str, payload: bytes) -> None:
    async with aiomqtt.Client(*BROKER, username=username, password=password) as client:
        await client.publish(topic, payload, qos=1)


def test_services_are_ready() -> None:
    assert httpx.get(API + "/readyz", timeout=5).json() == {"database_reachable": True}
    assert httpx.get(DEVICE_LAYER + "/readyz", timeout=5).json() == {
        "broker_connected": True,
        "database_reachable": True,
    }


def test_simulated_motors_appear_with_fresh_values() -> None:
    motors = eventually(
        lambda: {"motor-1", "motor-2", "motor-3"} <= set(get("/api/v1/motors").json()["motors"])
    )
    assert motors
    for motor in ("motor-1", "motor-2", "motor-3"):
        values = get(f"/api/v1/motors/{motor}/latest").json()["values"]
        assert {v["metric"] for v in values} == METRICS
        assert all(v["age_s"] < 5 for v in values), values
        assert all(v["quality"] == "good" for v in values)


def test_a_published_value_round_trips_to_the_api() -> None:
    device = f"itest-{uuid.uuid4().hex[:8]}"
    asyncio.run(
        publish(
            "simulator",
            os.environ["SIM_MQTT_PASSWORD"],
            f"devices/{device}/telemetry",
            telemetry(device, 42.5),
        )
    )

    def load_value() -> float | None:
        response = get(f"/api/v1/motors/{device}/latest")
        if response.status_code != 200:
            return None
        return next(v["value"] for v in response.json()["values"] if v["metric"] == "load")

    assert eventually(load_value) == 42.5


def test_wrong_password_is_refused() -> None:
    with pytest.raises(aiomqtt.MqttError):
        asyncio.run(publish("simulator", "wrong-password", "devices/x/telemetry", b"{}"))


def test_anonymous_client_is_refused() -> None:
    async def connect() -> None:
        async with aiomqtt.Client(*BROKER):
            pass

    with pytest.raises(aiomqtt.MqttError):
        asyncio.run(connect())


def test_device_layer_user_cannot_publish() -> None:
    """The ACL only grants device-layer *read* access; its publishes must be dropped."""
    device = f"itest-{uuid.uuid4().hex[:8]}"
    asyncio.run(
        publish(
            "device-layer",
            os.environ["DL_MQTT_PASSWORD"],
            f"devices/{device}/telemetry",
            telemetry(device, 1.0),
        )
    )
    time.sleep(3)  # give the pipeline time it would need to store the value
    assert get(f"/api/v1/motors/{device}/latest").status_code == 404


def test_simulator_user_cannot_read_telemetry() -> None:
    """The ACL only grants the simulator *write* access; it must not receive other devices' data."""

    async def try_to_read() -> bool:
        async with aiomqtt.Client(
            *BROKER, username="simulator", password=os.environ["SIM_MQTT_PASSWORD"]
        ) as client:
            await client.subscribe("devices/+/telemetry")
            try:
                async with asyncio.timeout(3):  # the simulator publishes every second
                    async for _ in client.messages:
                        return True
            except TimeoutError:
                return False
        return False

    assert asyncio.run(try_to_read()) is False


def test_malformed_message_is_rejected_not_fatal() -> None:
    before = httpx.get(DEVICE_LAYER + "/stats", timeout=5).json()["rejected"]
    asyncio.run(
        publish(
            "simulator", os.environ["SIM_MQTT_PASSWORD"], "devices/motor-1/telemetry", b"not json"
        )
    )
    eventually(lambda: httpx.get(DEVICE_LAYER + "/stats", timeout=5).json()["rejected"] > before)
    assert httpx.get(DEVICE_LAYER + "/readyz", timeout=5).status_code == 200
