from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api_gateway.app import create_app, get_store, parse_influx_time
from api_gateway.config import Settings
from iiot_common.storage import StorageError


class FakeStore:
    def __init__(self) -> None:
        self.rows: dict[str, list[dict[str, Any]]] = {}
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
    app = create_app(Settings(influx_token="unused", stale_after_s=10))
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


def test_page_is_served_with_security_headers(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "IIoT Data Hub" in response.text
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert client.get("/static/app.js").status_code == 200


def test_parse_influx_time_assumes_utc() -> None:
    assert parse_influx_time("2026-11-29T10:00:00.5").tzinfo is UTC
