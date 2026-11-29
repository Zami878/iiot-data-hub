"""Login, sessions, roles and CSRF (ADR-016)."""

import json
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from api_gateway.app import create_app, get_agent
from api_gateway.auth import hash_password
from api_gateway.config import Settings

SECRET = secrets.token_hex(32)  # random per test run: no secret-looking literal in the repo
CSRF = {"X-IIoT-CSRF": "1"}


@pytest.fixture
def users_file(tmp_path: Path) -> Path:
    path = tmp_path / "users.json"
    path.write_text(
        json.dumps(
            {
                "users": [
                    {
                        "username": "olga",
                        "role": "operator",
                        "password_hash": hash_password("olga-pw"),
                    },
                    {
                        "username": "max",
                        "role": "maintenance",
                        "password_hash": hash_password("max-pw"),
                    },
                ]
            }
        )
    )
    return path


@pytest.fixture
def app_and_calls(users_file: Path) -> Iterator[tuple[TestClient, list[httpx.Request]]]:
    calls: list[httpx.Request] = []

    def agent(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"status": "approved"})

    app = create_app(
        Settings(
            influx_token="x", users_path=users_file, jwt_secret=SECRET, service_token="svc-token"
        )
    )
    app.dependency_overrides[get_agent] = lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(agent), base_url="http://agent"
    )
    with TestClient(app) as client:
        yield client, calls


def login(client: TestClient, user: str, password: str) -> Any:
    return client.post("/api/v1/auth/login", json={"username": user, "password": password})


def test_everything_under_api_v1_needs_a_session(app_and_calls: tuple[TestClient, Any]) -> None:
    client, _ = app_and_calls
    assert client.get("/api/v1/overview").status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/healthz").status_code == 200  # health stays open for orchestration


def test_login_sets_a_safe_cookie_and_identifies_the_user(
    app_and_calls: tuple[TestClient, Any],
) -> None:
    client, _ = app_and_calls
    assert login(client, "olga", "wrong").status_code == 401
    assert login(client, "nobody", "x").status_code == 401
    response = login(client, "olga", "olga-pw")
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/api/v1/auth/me").json() == {"username": "olga", "role": "operator"}
    client.post("/api/v1/auth/logout", headers=CSRF)
    assert client.get("/api/v1/auth/me").status_code == 401


def test_writes_need_the_csrf_header(app_and_calls: tuple[TestClient, Any]) -> None:
    client, calls = app_and_calls
    login(client, "max", "max-pw")
    assert client.post("/api/v1/agent/proposals/P-1a2b3c4d/approve").status_code == 403
    assert calls == []


def test_roles_decide_who_may_approve_and_the_approver_is_passed_on(
    app_and_calls: tuple[TestClient, Any],
) -> None:
    client, calls = app_and_calls
    login(client, "olga", "olga-pw")
    assert (
        client.post("/api/v1/agent/proposals/P-1a2b3c4d/approve", headers=CSRF).status_code == 403
    )
    login(client, "max", "max-pw")
    assert (
        client.post("/api/v1/agent/proposals/P-1a2b3c4d/approve", headers=CSRF).status_code == 200
    )
    assert calls[0].headers["X-Authenticated-User"] == "max"


@pytest.mark.parametrize(
    "make_token",
    [
        lambda: jwt.encode(
            {"sub": "max", "role": "admin", "exp": datetime.now(UTC) + timedelta(hours=1)},
            "other-secret-of-sufficient-length!",
            algorithm="HS256",
        ),
        lambda: jwt.encode(
            {"sub": "max", "role": "admin", "exp": datetime.now(UTC) + timedelta(hours=1)},
            key="",
            algorithm="none",
        ),
        lambda: jwt.encode(
            {"sub": "max", "role": "admin", "exp": datetime.now(UTC) - timedelta(minutes=1)},
            SECRET,
            algorithm="HS256",
        ),
        lambda: jwt.encode(
            {"sub": "max", "role": "superuser", "exp": datetime.now(UTC) + timedelta(hours=1)},
            SECRET,
            algorithm="HS256",
        ),
    ],
    ids=["wrong-key", "alg-none", "expired", "unknown-role"],
)
def test_forged_or_expired_sessions_are_rejected(
    app_and_calls: tuple[TestClient, Any], make_token: Any
) -> None:
    client, _ = app_and_calls
    client.cookies.set("iiot_session", make_token())
    assert client.get("/api/v1/auth/me").status_code == 401


def test_repeated_failed_logins_are_blocked(app_and_calls: tuple[TestClient, Any]) -> None:
    client, _ = app_and_calls
    for _ in range(5):
        assert login(client, "max", "guess").status_code == 401
    assert login(client, "max", "max-pw").status_code == 429  # even the right password, for a while


def test_service_token_is_read_only(app_and_calls: tuple[TestClient, Any]) -> None:
    client, calls = app_and_calls
    headers = {"Authorization": "Bearer svc-token"}
    assert client.get("/api/v1/auth/me", headers=headers).json() == {
        "username": "mcp-server",
        "role": "operator",
    }
    assert (
        client.post("/api/v1/agent/proposals/P-1a2b3c4d/approve", headers=headers).status_code
        == 403
    )
    assert calls == []


def test_startup_refuses_to_run_open_without_secrets() -> None:
    with pytest.raises(RuntimeError, match="auth is required"):
        create_app(Settings(influx_token="x"))
