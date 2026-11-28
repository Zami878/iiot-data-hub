from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from simulator.app import create_app
from simulator.config import Settings

TOKEN = "test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    # Only an MQTT motor, pointed at a closed port: no servers bind, the broker is "down".
    settings = Settings(
        devices="motor-1:mqtt",
        mqtt_host="127.0.0.1",
        mqtt_port=1,
        mqtt_password="x",
        control_token=TOKEN,
        interval_s=0.05,
    )
    with TestClient(create_app(settings)) as c:
        yield c


def test_fault_endpoints_require_the_token(client: TestClient) -> None:
    body = {"device_id": "motor-1", "type": "overheating", "severity": 0.5, "ramp_s": 60}
    assert client.post("/faults", json=body).status_code == 401
    assert (
        client.post("/faults", json=body, headers={"Authorization": "Bearer wrong"}).status_code
        == 401
    )
    assert client.delete("/faults/motor-1").status_code == 401


def test_inject_and_clear_a_fault(client: TestClient) -> None:
    body = {"device_id": "motor-1", "type": "bearing_wear", "severity": 0.8, "ramp_s": 600}
    response = client.post("/faults", json=body, headers=AUTH)
    assert response.status_code == 201
    assert response.json()["fault"]["type"] == "bearing_wear"
    assert client.get("/devices").json()[0]["fault"]["severity"] == 0.8
    assert client.delete("/faults/motor-1", headers=AUTH).json()["fault"] is None


@pytest.mark.parametrize(
    "body",
    [
        {"device_id": "motor-1", "type": "meltdown", "severity": 0.5, "ramp_s": 1},
        {"device_id": "motor-1", "type": "overheating", "severity": 1.5, "ramp_s": 1},
        {"device_id": "motor-1", "type": "overheating", "severity": 0.5, "ramp_s": -1},
        {"device_id": "Motor 1", "type": "overheating", "severity": 0.5, "ramp_s": 1},
    ],
)
def test_invalid_fault_requests_are_rejected(client: TestClient, body: dict[str, object]) -> None:
    assert client.post("/faults", json=body, headers=AUTH).status_code == 422


def test_unknown_device_is_404(client: TestClient) -> None:
    body = {"device_id": "motor-9", "type": "overheating", "severity": 0.5, "ramp_s": 1}
    assert client.post("/faults", json=body, headers=AUTH).status_code == 404


def test_readiness_reports_broker_down(client: TestClient) -> None:
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"mqtt_connected": False}
    assert client.get("/healthz").status_code == 200
