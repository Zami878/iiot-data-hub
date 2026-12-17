import json
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from api_gateway.app import create_app, get_agent, get_cmms, get_store, parse_influx_time
from api_gateway.config import Settings
from iiot_common.storage import StorageError


class FakeStore:
    def __init__(self) -> None:
        self.rows: dict[str, list[dict[str, Any]]] = {}
        self.predictions: dict[str, dict[str, Any]] = {}
        self.history_calls: list[tuple[str, str, int, int]] = []
        self.faults: list[dict[str, Any]] = []
        self.fail = False

    async def ping(self) -> bool:
        return not self.fail

    async def latest_readings(
        self, device_id: str, lookback_s: int = 300
    ) -> Sequence[dict[str, Any]]:
        if self.fail:
            raise StorageError("down")
        return self.rows.get(device_id, [])

    async def device_ids(self, lookback_s: int = 3600) -> list[str]:
        if self.fail:
            raise StorageError("down")
        return sorted(self.rows)

    async def latest_prediction(
        self, device_id: str, lookback_s: int = 600
    ) -> dict[str, Any] | None:
        if self.fail:
            raise StorageError("down")
        return self.predictions.get(device_id)

    async def history(
        self, device_id: str, metric: str, minutes: int, bin_s: int
    ) -> list[dict[str, Any]]:
        self.history_calls.append((device_id, metric, minutes, bin_s))
        return [{"t": "2026-11-29T10:00:00", "v": 1.5}, {"t": "2026-11-29T10:00:05", "v": 1.6}]

    async def fault_predictions(self, hours: int = 24) -> list[dict[str, Any]]:
        if self.fail:
            raise StorageError("down")
        return [dict(r) for r in self.faults]


def row(metric: str, value: float, unit: str, age_s: float) -> dict[str, Any]:
    ts = datetime.now(UTC) - timedelta(seconds=age_s)
    # InfluxDB's JSON format: UTC without a timezone suffix
    return {
        "time": ts.replace(tzinfo=None).isoformat(),
        "metric": metric,
        "value": value,
        "unit": unit,
        "quality": "good",
        "source_protocol": "mqtt",
    }


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()


@pytest.fixture
def client(store: FakeStore) -> Iterator[TestClient]:
    app = create_app(Settings(influx_token="unused", auth_required=False, stale_after_s=10))
    app.dependency_overrides[get_store] = lambda: store
    with TestClient(app) as c:
        yield c


def test_latest_returns_values_and_marks_old_ones_stale(
    client: TestClient, store: FakeStore
) -> None:
    store.rows["motor-1"] = [row("load", 61.5, "percent", 1), row("temperature", 52.0, "degC", 30)]
    response = client.get("/api/v1/motors/motor-1/latest")
    assert response.status_code == 200
    values = {v["metric"]: v for v in response.json()["values"]}
    assert values["load"]["value"] == 61.5
    assert values["load"]["quality"] == "good"
    assert values["temperature"]["quality"] == "stale"
    assert values["temperature"]["age_s"] >= 30
    assert values["load"]["source_protocol"] == "mqtt"


def test_unknown_motor_is_404(client: TestClient) -> None:
    assert client.get("/api/v1/motors/motor-9/latest").status_code == 404


@pytest.mark.parametrize("bad_id", ["Motor-1", "motor_1", "x" * 65, "a'%20OR%201=1"])
def test_invalid_ids_are_rejected_before_any_query(client: TestClient, bad_id: str) -> None:
    assert client.get(f"/api/v1/motors/{bad_id}/latest").status_code == 422


def test_database_down_gives_503_not_500(client: TestClient, store: FakeStore) -> None:
    store.fail = True
    assert client.get("/api/v1/motors").status_code == 503
    assert client.get("/api/v1/motors/motor-1/latest").status_code == 503
    assert client.get("/readyz").status_code == 503
    assert client.get("/healthz").status_code == 200


def test_motor_list(client: TestClient, store: FakeStore) -> None:
    store.rows = {"motor-2": [], "motor-1": []}
    assert client.get("/api/v1/motors").json() == {"motors": ["motor-1", "motor-2"]}


def test_api_responses_carry_security_headers(client: TestClient) -> None:
    response = client.get("/healthz")
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_parse_influx_time_assumes_utc() -> None:
    assert parse_influx_time("2026-11-29T10:00:00.5").tzinfo is UTC


PREDICTION_ROW = {
    "time": "2026-11-29T10:00:00",
    "device_id": "motor-2",
    "model_version": "v1",
    "anomaly_score": 0.87,
    "fault_class": "bearing_wear",
    "fault_probability": 0.92,
    "severity": "high",
    "severity_level": 0.78,
    "rul_hours": 3.4,
    "health_score": 41.0,
    "explanation": "Bearing wear (92% confidence)",
    "top_factors": json.dumps(
        [{"feature": "vibration_rms", "label": "Vibration RMS", "value": 6.85, "impact": 0.41}]
    ),
}


def test_prediction_endpoint(client: TestClient, store: FakeStore) -> None:
    store.predictions["motor-2"] = PREDICTION_ROW
    body = client.get("/api/v1/motors/motor-2/prediction").json()
    assert body["fault_class"] == "bearing_wear"
    assert body["top_factors"][0]["label"] == "Vibration RMS"
    assert client.get("/api/v1/motors/motor-1/prediction").status_code == 404


def test_healthy_prediction_without_rul(client: TestClient, store: FakeStore) -> None:
    row = {k: v for k, v in PREDICTION_ROW.items() if k != "rul_hours"} | {"top_factors": None}
    store.predictions["motor-2"] = row
    body = client.get("/api/v1/motors/motor-2/prediction").json()
    assert body["rul_hours"] is None
    assert body["top_factors"] == []


def test_history_picks_a_bin_size_and_validates_input(client: TestClient, store: FakeStore) -> None:
    body = client.get("/api/v1/motors/motor-1/history?metric=vibration&minutes=60").json()
    assert body["bin_s"] == 20  # 60 min / 180 points
    assert len(body["points"]) == 2
    assert store.history_calls == [("motor-1", "vibration", 60, 20)]
    assert client.get("/api/v1/motors/motor-1/history?metric=pressure").status_code == 422
    assert client.get("/api/v1/motors/motor-1/history?metric=load&minutes=0").status_code == 422
    assert client.get("/api/v1/motors/motor-1/history?metric=load&minutes=9999").status_code == 422


def test_overview_combines_values_and_predictions(client: TestClient, store: FakeStore) -> None:
    store.rows = {
        "motor-1": [row("load", 60.0, "percent", 1)],
        "motor-2": [row("load", 70.0, "percent", 1)],
    }
    store.predictions["motor-2"] = PREDICTION_ROW
    motors = client.get("/api/v1/overview").json()["motors"]
    assert [m["device_id"] for m in motors] == ["motor-1", "motor-2"]
    assert motors[0]["prediction"] is None
    assert motors[1]["prediction"]["health_score"] == 41.0


def test_registry_defines_the_plant_motors(store: FakeStore, tmp_path: Path) -> None:
    """Registered motors are listed even without data; unregistered sources are not."""
    registry = tmp_path / "devices.yaml"
    registry.write_text(
        "devices:\n"
        "  - {device_id: motor-1, protocol: mqtt}\n"
        "  - {device_id: motor-7, protocol: mqtt}\n"
    )
    app = create_app(Settings(influx_token="unused", auth_required=False, registry_path=registry))
    app.dependency_overrides[get_store] = lambda: store
    store.rows = {
        "motor-1": [row("load", 60.0, "percent", 1)],
        "itest-1234": [row("load", 1.0, "percent", 1)],
    }
    with TestClient(app) as c:
        motors = c.get("/api/v1/overview").json()["motors"]
        assert [m["device_id"] for m in motors] == ["motor-1", "motor-7"]
        assert motors[1]["values"] == []  # silent motor still listed
        assert c.get("/api/v1/motors").json() == {"motors": ["motor-1", "motor-7"]}


def test_agent_chat_is_forwarded_with_status_and_body(store: FakeStore) -> None:
    seen: list[dict[str, Any]] = []

    def agent_handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(429, json={"detail": "Too many questions; please wait a minute."})

    app = create_app(Settings(influx_token="unused", auth_required=False))
    app.dependency_overrides[get_store] = lambda: store
    fake_agent = httpx.AsyncClient(
        transport=httpx.MockTransport(agent_handler), base_url="http://agent"
    )
    app.dependency_overrides[get_agent] = lambda: fake_agent
    with TestClient(app) as c:
        response = c.post("/api/v1/agent/chat", json={"message": "Status of motor 2?"})
    assert response.status_code == 429
    assert "Too many" in response.json()["detail"]
    assert seen == [{"message": "Status of motor 2?"}]


def test_agent_unreachable_gives_503(store: FakeStore) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    app = create_app(Settings(influx_token="unused", auth_required=False))
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_agent] = lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(down), base_url="http://agent"
    )
    with TestClient(app) as c:
        assert c.post("/api/v1/agent/chat", json={"message": "hi"}).status_code == 503


def test_prescription_sends_the_latest_prediction_to_the_cmms(store: FakeStore) -> None:
    sent: list[dict[str, Any]] = []

    def cmms_handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"motor_id": "motor-2", "urgency": "urgent"})

    store.predictions["motor-2"] = PREDICTION_ROW
    app = create_app(Settings(influx_token="unused", auth_required=False))
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_cmms] = lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(cmms_handler), base_url="http://cmms"
    )
    with TestClient(app) as c:
        assert c.get("/api/v1/motors/motor-2/prescription").json()["urgency"] == "urgent"
        assert c.get("/api/v1/motors/motor-1/prescription").status_code == 404  # no prediction yet
    assert sent[0]["motor_id"] == "motor-2"
    assert sent[0]["prediction"]["fault_class"] == "bearing_wear"


def test_proposal_decisions_are_validated_before_forwarding(store: FakeStore) -> None:
    paths: list[str] = []

    def agent_handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json={"status": "approved"})

    app = create_app(Settings(influx_token="unused", auth_required=False))
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_agent] = lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(agent_handler), base_url="http://agent"
    )
    with TestClient(app) as c:
        assert c.post("/api/v1/agent/proposals/P-1a2b3c4d/approve").status_code == 200
        assert c.post("/api/v1/agent/proposals/P-1a2b3c4d/delete").status_code == 422
        assert c.post("/api/v1/agent/proposals/../../chat/approve").status_code in (404, 422)
    assert paths == ["/proposals/P-1a2b3c4d/approve"]


def test_vision_inputs_are_validated_before_forwarding(store: FakeStore) -> None:
    app = create_app(Settings(influx_token="unused", auth_required=False))
    app.dependency_overrides[get_store] = lambda: store
    with TestClient(app) as c:
        assert c.get("/api/v1/vision/images/../../etc.png").status_code in (404, 422)
        assert c.get("/api/v1/vision/images/part-1.png").status_code == 422
        too_big = b"x" * 1_000_001
        assert c.post("/api/v1/vision/inspect", content=too_big).status_code == 413


def test_alerts_group_fault_predictions_into_episodes(client: TestClient, store: FakeStore) -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    store.faults = [
        {
            "time": (now - timedelta(seconds=s)).isoformat(),
            "device_id": "motor-2",
            "fault_class": "bearing_wear",
            "severity": "high",
            "health_score": 30.0,
        }
        for s in (40, 30, 20, 10)
    ]
    [episode] = client.get("/api/v1/alerts?hours=1").json()
    assert episode["device_id"] == "motor-2"
    assert episode["ongoing"] is True
    assert episode["predictions"] == 4
    assert client.get("/api/v1/alerts?hours=0").status_code == 422
    store.fail = True
    assert client.get("/api/v1/alerts").status_code == 503


def test_edge_stats_are_null_when_services_are_unreachable() -> None:
    settings = Settings(
        influx_token="unused",
        auth_required=False,
        device_layer_url="http://127.0.0.1:9",  # nothing listens on the discard port
        feature_url="http://127.0.0.1:9",
    )
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/v1/edge").json() == {"device_layer": None, "feature_service": None}
