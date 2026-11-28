from fastapi.testclient import TestClient

from device_layer.app import create_app
from device_layer.config import Settings


def test_liveness_answers_even_when_dependencies_are_down() -> None:
    settings = Settings(
        mqtt_host="127.0.0.1",
        mqtt_port=1,  # nothing listens here
        mqtt_password="x",
        influx_url="http://127.0.0.1:1",
        influx_token="x",
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/healthz").status_code == 200
        ready = client.get("/readyz")
        assert ready.status_code == 503
        assert ready.json() == {
            "mqtt_connected": False,
            "publisher_connected": False,
            "database_reachable": False,
        }
