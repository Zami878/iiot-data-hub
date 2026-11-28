from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from iiot_common.features import FEATURE_NAMES
from ml_service.app import create_app, parse
from ml_service.config import Settings

MODEL_DIR = Path(__file__).resolve().parents[3] / "ml" / "models" / "v1"
VECTOR = {
    "device_id": "motor-1",
    "window_start": "2026-11-29T10:00:00Z",
    "window_end": "2026-11-29T10:01:00Z",
    "n_samples": 60,
    "features": dict.fromkeys(FEATURE_NAMES, 1.0),
}


@pytest.fixture
def client() -> Iterator[TestClient]:
    settings = Settings(
        model_dir=MODEL_DIR,
        mqtt_port=1,
        mqtt_password="x",
        influx_url="http://127.0.0.1:1",
        influx_token="x",
    )
    with TestClient(create_app(settings)) as c:
        yield c


def test_predict_endpoint_returns_a_valid_prediction(client: TestClient) -> None:
    response = client.post("/predict", json=VECTOR)
    assert response.status_code == 200
    body = response.json()
    assert body["model_version"] == "v1"
    assert 0 <= body["health_score"] <= 100


def test_predict_rejects_incomplete_features(client: TestClient) -> None:
    bad = VECTOR | {"features": {"load_mean": 1.0}}
    assert client.post("/predict", json=bad).status_code == 422


def test_model_endpoint_exposes_card_without_hashes(client: TestClient) -> None:
    card = client.get("/model").json()
    assert card["version"] == "v1"
    assert card["metrics_test"]["fault_class_macro_f1"] > 0.85
    assert "sha256" not in card


def test_not_ready_without_broker(client: TestClient) -> None:
    assert client.get("/readyz").status_code == 503


def test_parse_checks_topic() -> None:
    import json

    payload = json.dumps(VECTOR).encode()
    assert parse("iiot/v1/features/motor-1", payload).device_id == "motor-1"
    with pytest.raises(ValueError, match="does not match"):
        parse("iiot/v1/features/motor-2", payload)
