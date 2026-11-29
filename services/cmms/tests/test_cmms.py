from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cmms.app import create_app
from cmms.config import Settings
from cmms.rules import load_rules, prescribe, urgency_for

ROOT = Path(__file__).resolve().parents[3]
RULES = ROOT / "deploy/compose/cmms/prescriptions.yaml"
PARTS = ROOT / "deploy/compose/cmms/parts.yaml"
AUTH = {"Authorization": "Bearer t0ken"}
BEARING = {
    "fault_class": "bearing_wear",
    "fault_probability": 0.97,
    "severity": "high",
    "rul_hours": 2.5,
    "health_score": 30,
}


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(
        Settings(db_path=tmp_path / "cmms.db", parts_path=PARTS, rules_path=RULES, token="t0ken")
    )
    with TestClient(app) as c:
        yield c


def test_the_deployed_rule_table_covers_every_fault_class() -> None:
    table = load_rules(RULES)
    assert set(table.rules) == {"bearing_wear", "overheating", "imbalance", "electrical"}


@pytest.mark.parametrize(
    ("hours", "level"),
    [(None, "low"), (1, "urgent"), (4, "urgent"), (10, "high"), (100, "medium"), (500, "low")],
)
def test_urgency_follows_time_to_failure(hours: float | None, level: str) -> None:
    assert urgency_for(hours, load_rules(RULES)) == level


def test_prescription_checks_stock() -> None:
    stock = {
        "BRG-6309-2RS": {"name": "bearing", "stock": 0, "lead_time_days": 3},
        "GRS-LIX-400": {"name": "grease", "stock": 5, "lead_time_days": 2},
    }
    p = prescribe("motor-2", BEARING, load_rules(RULES), stock)
    assert p.urgency == "urgent"
    assert p.downtime_hours == 3
    assert p.all_parts_available is False
    assert [x.available for x in p.parts] == [False, True]
    assert "97%" in p.basis


def test_healthy_motor_needs_no_action() -> None:
    p = prescribe("motor-1", {"fault_class": "none", "health_score": 98}, load_rules(RULES), {})
    assert p.urgency == "none" and p.parts == []


def test_every_endpoint_but_health_needs_the_token(client: TestClient) -> None:
    assert client.get("/healthz").status_code == 200
    assert client.get("/parts").status_code == 401
    assert client.get("/tickets", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_ticket_lifecycle_reserves_and_returns_parts(client: TestClient) -> None:
    def stock(sku: str) -> int:
        parts = client.get("/parts", headers=AUTH).json()
        return int(next(p["stock"] for p in parts if p["sku"] == sku))

    before = stock("BRG-6309-2RS")
    body = {
        "motor_id": "motor-2",
        "title": "Replace drive-end bearing",
        "priority": "urgent",
        "parts": [{"sku": "BRG-6309-2RS", "qty": 1}, {"sku": "CON-3P-25", "qty": 1}],
        "created_by": "test",
    }
    ticket = client.post("/tickets", json=body, headers=AUTH).json()
    assert ticket["id"] == "T-0001" and ticket["status"] == "open"
    assert ticket["reserved"] == [
        {"sku": "BRG-6309-2RS", "qty": 1}
    ]  # contactor is out of stock: not reserved
    assert stock("BRG-6309-2RS") == before - 1

    start = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    scheduled = client.post("/tickets/T-0001/schedule", json={"start": start}, headers=AUTH).json()
    assert scheduled["status"] == "scheduled"

    assert (
        client.post("/tickets/T-0001/status", json={"status": "cancelled"}, headers=AUTH).json()[
            "status"
        ]
        == "cancelled"
    )
    assert stock("BRG-6309-2RS") == before  # returned
    assert (
        client.post("/tickets/T-0001/status", json={"status": "open"}, headers=AUTH).status_code
        == 409
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"motor_id": "Motor 2", "title": "x" * 5, "priority": "high"},
        {"motor_id": "motor-2", "title": "ok title", "priority": "whenever"},
        {
            "motor_id": "motor-2",
            "title": "ok title",
            "priority": "high",
            "parts": [{"sku": "BRG-6309-2RS", "qty": 999}],
        },
        {
            "motor_id": "motor-2",
            "title": "ok title",
            "priority": "high",
            "parts": [{"sku": "NOPE-1", "qty": 1}],
        },
    ],
)
def test_invalid_tickets_are_rejected(client: TestClient, bad: dict[str, object]) -> None:
    assert client.post("/tickets", json=bad, headers=AUTH).status_code == 422


def test_scheduling_far_in_the_future_or_past_is_rejected(client: TestClient) -> None:
    client.post(
        "/tickets",
        json={"motor_id": "motor-1", "title": "Inspect", "priority": "low"},
        headers=AUTH,
    )
    for delta in (timedelta(days=-1), timedelta(days=60)):
        start = (datetime.now(UTC) + delta).isoformat()
        assert (
            client.post("/tickets/T-0001/schedule", json={"start": start}, headers=AUTH).status_code
            == 422
        )


def test_evaluate_endpoint(client: TestClient) -> None:
    p = client.post(
        "/prescriptions/evaluate", json={"motor_id": "motor-2", "prediction": BEARING}, headers=AUTH
    ).json()
    assert (
        p["fault"] == "bearing_wear"
        and p["urgency"] == "urgent"
        and p["all_parts_available"] is True
    )
