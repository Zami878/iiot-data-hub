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
from datetime import UTC, datetime, timedelta
from typing import Any

import aiomqtt
import httpx
import pytest

from iiot_common.messages import FeatureVector

pytestmark = pytest.mark.integration

API = "http://127.0.0.1:8000"
DEVICE_LAYER = "http://127.0.0.1:8001"
SIMULATOR = "http://127.0.0.1:8002"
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


_session: httpx.Client | None = None


def session() -> httpx.Client:
    """A signed-in client (ADR-016): the maintenance demo user, with the CSRF header on writes.
    Cookies are per host, not per port, so the same client also works via the dashboard (8080)."""
    global _session
    if _session is None:
        client = httpx.Client(base_url=API, timeout=10, headers={"X-IIoT-CSRF": "1"})
        password = os.environ["MAINTENANCE_PASSWORD"]
        client.post(
            "/api/v1/auth/login", json={"username": "maintenance", "password": password}
        ).raise_for_status()
        _session = client
    return _session


def get(path: str) -> httpx.Response:
    return session().get(path)


def telemetry(device: str, load: float, ts: datetime | None = None) -> bytes:
    return json.dumps(
        {
            "device": device,
            "ts": (ts or datetime.now(UTC)).isoformat(),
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
        "mqtt_connected": True,
        "modbus_connected": True,
        "opcua_connected": True,
        "publisher_connected": True,
        "database_reachable": True,
    }


def test_simulated_motors_appear_with_fresh_values() -> None:
    motors = eventually(
        lambda: {"motor-1", "motor-2", "motor-3"} <= set(get("/api/v1/motors").json()["motors"])
    )  # the registry lists them; the loop below checks that their data is fresh
    assert motors
    for motor in ("motor-1", "motor-2", "motor-3"):
        values = get(f"/api/v1/motors/{motor}/latest").json()["values"]
        assert {v["metric"] for v in values} == METRICS
        assert all(v["age_s"] < 5 for v in values), values
        assert all(v["quality"] == "good" for v in values)


def test_each_motor_arrives_through_its_own_protocol() -> None:
    expected = {"motor-1": "mqtt", "motor-2": "modbus", "motor-3": "opcua"}
    for motor, protocol in expected.items():
        values = eventually(lambda m=motor: get(f"/api/v1/motors/{m}/latest").json()["values"])
        assert {v["source_protocol"] for v in values} == {protocol}, motor
    stats = httpx.get(DEVICE_LAYER + "/stats", timeout=5).json()
    assert stats["devices_online"] == {"motor-2": True, "motor-3": True}


def vibration(motor: str) -> float:
    values = get(f"/api/v1/motors/{motor}/latest").json()["values"]
    return float(next(v["value"] for v in values if v["metric"] == "vibration"))


def test_fault_injection_reaches_the_api_through_modbus() -> None:
    """Inject bearing wear on the Modbus motor; vibration must enter the ISO 10816 damage zone."""
    auth = {"Authorization": f"Bearer {os.environ['SIM_CONTROL_TOKEN']}"}
    fault = {"device_id": "motor-2", "type": "bearing_wear", "severity": 1.0, "ramp_s": 0}
    try:
        response = httpx.post(SIMULATOR + "/faults", json=fault, headers=auth, timeout=5)
        assert response.status_code == 201, response.text
        eventually(lambda: vibration("motor-2") > 7.1, timeout_s=15)
    finally:
        httpx.delete(SIMULATOR + "/faults/motor-2", headers=auth, timeout=5)
    eventually(lambda: vibration("motor-2") < 2.8, timeout_s=15)


def test_feature_vectors_flow_for_every_protocol() -> None:
    """Readings from all three protocols become 60 s feature windows on iiot/v1/features/+."""

    async def collect() -> dict[str, FeatureVector]:
        seen: dict[str, FeatureVector] = {}
        async with aiomqtt.Client(
            *BROKER, username="ml-service", password=os.environ["ML_MQTT_PASSWORD"]
        ) as client:
            await client.subscribe("iiot/v1/features/+", qos=1)
            async with asyncio.timeout(60):  # first window needs 30 samples
                async for message in client.messages:
                    vector = FeatureVector.model_validate_json(bytes(message.payload))
                    seen[vector.device_id] = vector
                    if {"motor-1", "motor-2", "motor-3"} <= set(seen):
                        return seen
        return seen

    vectors = asyncio.run(collect())
    for motor in ("motor-1", "motor-2", "motor-3"):
        assert vectors[motor].n_samples >= 30
        assert 1400 < vectors[motor].features["speed_mean"] < 1500


ML_SERVICE = f"http://127.0.0.1:{os.environ.get('ML_HOST_PORT', '8004')}"


def test_every_motor_gets_a_prediction() -> None:
    for motor in ("motor-1", "motor-2", "motor-3"):
        body = eventually(
            lambda m=motor: (
                get(f"/api/v1/motors/{m}/prediction").json()
                if get(f"/api/v1/motors/{m}/prediction").status_code == 200
                else None
            ),
            timeout_s=90,
        )
        assert body["model_version"] == "v1"
        assert 0 <= body["health_score"] <= 100
    model = httpx.get(ML_SERVICE + "/model", timeout=5).json()
    assert model["version"] == "v1"


def test_injected_bearing_wear_is_diagnosed_by_the_live_model() -> None:
    """Fault on the Modbus motor -> features -> model -> API says bearing wear, with RUL."""
    auth = {"Authorization": f"Bearer {os.environ['SIM_CONTROL_TOKEN']}"}
    fault = {"device_id": "motor-2", "type": "bearing_wear", "severity": 1.0, "ramp_s": 60}

    def diagnosed() -> dict[str, Any] | None:
        response = get("/api/v1/motors/motor-2/prediction")
        if response.status_code != 200:
            return None
        body: dict[str, Any] = response.json()
        return body if body["fault_class"] == "bearing_wear" and body["age_s"] < 30 else None

    try:
        assert (
            httpx.post(SIMULATOR + "/faults", json=fault, headers=auth, timeout=5).status_code
            == 201
        )
        prediction = eventually(diagnosed, timeout_s=150, interval_s=2)
    finally:
        httpx.delete(SIMULATOR + "/faults/motor-2", headers=auth, timeout=5)
    assert prediction["health_score"] < 70
    assert prediction["rul_hours"] is not None
    assert prediction["top_factors"], prediction
    assert "Bearing wear" in prediction["explanation"]


def test_overview_has_values_and_predictions() -> None:
    motors = get("/api/v1/overview").json()["motors"]
    # exactly the registered plant motors: test devices never appear on the dashboard
    assert [m["device_id"] for m in motors] == ["motor-1", "motor-2", "motor-3"]
    assert all(m["values"] for m in motors)


def test_assistant_endpoint_is_wired_through_the_dashboard() -> None:
    """Dashboard (nginx) -> gateway -> agent, without calling the model: an invalid request is
    rejected by the agent's validation (422), proving every hop answers. Costs nothing."""
    dashboard = f"http://127.0.0.1:{os.environ.get('DASHBOARD_HOST_PORT', '8080')}"
    response = session().post(f"{dashboard}/api/v1/agent/chat", json={"message": ""}, timeout=30)
    assert response.status_code == 422, response.text


def test_injected_fault_gets_a_prescription_with_parts() -> None:
    """Fault -> model -> CMMS rules: an urgent prescription with actions and stock-checked parts."""
    auth = {"Authorization": f"Bearer {os.environ['SIM_CONTROL_TOKEN']}"}
    fault = {"device_id": "motor-2", "type": "bearing_wear", "severity": 1.0, "ramp_s": 60}

    def prescribed() -> dict[str, Any] | None:
        response = get("/api/v1/motors/motor-2/prescription")
        if response.status_code != 200:
            return None
        body: dict[str, Any] = response.json()
        return body if body["fault"] == "bearing_wear" else None

    try:
        assert (
            httpx.post(SIMULATOR + "/faults", json=fault, headers=auth, timeout=5).status_code
            == 201
        )
        rx = eventually(prescribed, timeout_s=150, interval_s=2)
    finally:
        httpx.delete(SIMULATOR + "/faults/motor-2", headers=auth, timeout=5)
    assert rx["urgency"] in {"urgent", "high"}
    assert rx["actions"] and rx["downtime_hours"] > 0
    assert {p["sku"] for p in rx["parts"]} == {"BRG-6309-2RS", "GRS-LIX-400"}


def test_maintenance_endpoints_answer_through_the_dashboard() -> None:
    dashboard = f"http://127.0.0.1:{os.environ.get('DASHBOARD_HOST_PORT', '8080')}"
    parts = session().get(f"{dashboard}/api/v1/parts", timeout=10).json()
    assert {"BRG-6309-2RS", "CON-3P-25"} <= {p["sku"] for p in parts}
    assert session().get(f"{dashboard}/api/v1/tickets", timeout=10).status_code == 200
    # an unknown proposal can't be approved (and nothing is written)
    missing = session().post(f"{dashboard}/api/v1/agent/proposals/P-00000000/approve", timeout=10)
    assert missing.status_code == 409


def test_vision_camera_inspects_parts_and_uploads_work() -> None:
    """Camera -> classifier -> API; plus a generated crack image uploaded via the dashboard."""
    import numpy as np

    from vision_service.app import to_png
    from vision_service.generator import generate

    stats = eventually(
        lambda: (
            get("/api/v1/vision/stats").json()
            if get("/api/v1/vision/stats").json()["inspected"]
            else None
        )
    )
    assert stats["model_version"] == "vision-v1"
    latest = get("/api/v1/vision/inspections?limit=1").json()[0]
    image = get(f"/api/v1/vision/images/{latest['id']}.png")
    assert image.headers["content-type"] == "image/png" and image.content[:4] == b"\x89PNG"

    dashboard = f"http://127.0.0.1:{os.environ.get('DASHBOARD_HOST_PORT', '8080')}"
    crack = to_png(generate(np.random.default_rng(7), "crack").image)
    result = session().post(f"{dashboard}/api/v1/vision/inspect", content=crack, timeout=10).json()
    assert result["defect"] == "crack" and result["verdict"] == "fail" and result["bbox"]


def test_api_requires_sign_in_and_roles_are_enforced() -> None:
    """ADR-016: no session -> 401; an operator may read but not approve."""
    dashboard = f"http://127.0.0.1:{os.environ.get('DASHBOARD_HOST_PORT', '8080')}"
    assert httpx.get(f"{dashboard}/api/v1/overview", timeout=10).status_code == 401
    wrong = httpx.post(
        f"{API}/api/v1/auth/login", json={"username": "operator", "password": "wrong"}, timeout=10
    )
    assert wrong.status_code == 401
    with httpx.Client(base_url=API, timeout=10, headers={"X-IIoT-CSRF": "1"}) as operator:
        operator.post(
            "/api/v1/auth/login",
            json={"username": "operator", "password": os.environ["OPERATOR_PASSWORD"]},
        ).raise_for_status()
        assert operator.get("/api/v1/overview").status_code == 200
        assert operator.post("/api/v1/agent/proposals/P-00000000/approve").status_code == 403


def test_fault_api_requires_the_token() -> None:
    fault = {"device_id": "motor-2", "type": "overheating", "severity": 1.0, "ramp_s": 0}
    assert httpx.post(SIMULATOR + "/faults", json=fault, timeout=5).status_code == 401
    wrong = {"Authorization": "Bearer wrong"}
    assert httpx.delete(SIMULATOR + "/faults/motor-2", headers=wrong, timeout=5).status_code == 401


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
        return float(next(v["value"] for v in response.json()["values"] if v["metric"] == "load"))

    assert eventually(load_value) == 42.5


def test_a_device_whose_clock_runs_an_hour_fast_stays_visible() -> None:
    """Its readings get their arrival time at the edge, so it isn't hidden as 'future' data."""
    device = f"itest-{uuid.uuid4().hex[:8]}"
    future = datetime.now(UTC) + timedelta(hours=1)
    payload = telemetry(device, 77.0, ts=future)
    asyncio.run(
        publish(
            "simulator", os.environ["SIM_MQTT_PASSWORD"], f"devices/{device}/telemetry", payload
        )
    )

    def latest() -> tuple[float, datetime] | None:
        response = get(f"/api/v1/motors/{device}/latest")
        if response.status_code != 200:
            return None
        load = next(v for v in response.json()["values"] if v["metric"] == "load")
        return float(load["value"]), datetime.fromisoformat(load["ts"])

    result = eventually(latest)
    assert result is not None
    value, ts = result
    assert value == 77.0
    assert ts < datetime.now(UTC) + timedelta(minutes=1)  # restamped, not an hour ahead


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
