"""Login, sessions and roles for the API (ADR-016).

- Users come from a generated JSON file with Argon2 password hashes (never plain passwords).
- A successful login sets a signed JWT in an HttpOnly, SameSite=Strict cookie (8 h).
- A middleware guards every /api/v1 route except login: no valid session -> 401.
- Requests that change something must also carry `X-IIoT-CSRF: 1`; other websites can't add custom
  headers to a cross-site request, so this blocks CSRF together with SameSite=Strict.
- Internal services (the MCP server) authenticate with a bearer service token, as role `operator`.
"""

import json
import secrets
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

Role = Literal["operator", "maintenance", "admin"]
RANK: dict[str, int] = {"operator": 1, "maintenance": 2, "admin": 3}
COOKIE = "iiot_session"
CSRF_HEADER = "x-iiot-csrf"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
OPEN_PATHS = {"/api/v1/auth/login"}
_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash("not-a-real-password")  # keeps unknown-user logins as slow as real ones


@dataclass(frozen=True)
class User:
    username: str
    role: Role
    via: Literal["session", "service", "dev"] = "session"

    def can(self, role: Role) -> bool:
        return RANK[self.role] >= RANK[role]


class UserStore:
    def __init__(self, path: Path) -> None:
        data = json.loads(path.read_text())
        self._users = {u["username"]: u for u in data["users"]}
        for u in self._users.values():
            if u["role"] not in RANK:
                raise ValueError(f"unknown role {u['role']!r} for {u['username']}")

    def verify(self, username: str, password: str) -> User | None:
        record = self._users.get(username)
        try:
            _hasher.verify(record["password_hash"] if record else _DUMMY_HASH, password)
        except VerificationError, InvalidHashError:
            return None
        return User(username, record["role"]) if record else None


def hash_password(password: str) -> str:
    return _hasher.hash(password)


class Sessions:
    def __init__(self, secret: str, hours: float) -> None:
        self._secret = secret
        self._hours = hours

    def issue(self, user: User) -> str:
        now = datetime.now(UTC)
        claims = {
            "sub": user.username,
            "role": user.role,
            "iat": now,
            "exp": now + timedelta(hours=self._hours),
            "jti": secrets.token_hex(8),
        }
        return jwt.encode(claims, self._secret, algorithm="HS256")

    def read(self, token: str) -> User | None:
        try:
            # algorithms is fixed: a token claiming "none" or another algorithm is rejected
            claims = jwt.decode(
                token,
                self._secret,
                algorithms=["HS256"],
                options={"require": ["exp", "sub", "role"]},
            )
        except jwt.PyJWTError:
            return None
        role = claims.get("role")
        return User(claims["sub"], role) if role in RANK else None


class LoginLimiter:
    """At most `limit` failed logins per key (username, client address) per `window_s`."""

    def __init__(self, limit: int = 5, window_s: float = 300) -> None:
        self._limit, self._window = limit, window_s
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def blocked(self, *keys: str) -> bool:
        now = time.monotonic()
        for key in keys:
            q = self._failures[key]
            while q and now - q[0] > self._window:
                q.popleft()
            if len(q) >= self._limit:
                return True
        return False

    def failed(self, *keys: str) -> None:
        for key in keys:
            self._failures[key].append(time.monotonic())


def make_middleware(
    sessions: Sessions | None, service_token: str | None
) -> Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]:
    """None for `sessions` = auth disabled (unit tests only): every request is a dev admin."""

    async def middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        if not path.startswith("/api/v1/") or path in OPEN_PATHS:
            return await call_next(request)
        if sessions is None:
            request.state.user = User("dev", "admin", "dev")
            return await call_next(request)
        user: User | None = None
        bearer = request.headers.get("authorization", "")
        if service_token and secrets.compare_digest(
            bearer.encode(), f"Bearer {service_token}".encode()
        ):
            user = User("mcp-server", "operator", "service")
        elif token := request.cookies.get(COOKIE):
            user = sessions.read(token)
        if user is None:
            return JSONResponse(
                {"detail": "Please sign in."}, status_code=status.HTTP_401_UNAUTHORIZED
            )
        if (
            user.via == "session"
            and request.method in UNSAFE_METHODS
            and request.headers.get(CSRF_HEADER) != "1"
        ):
            return JSONResponse(
                {"detail": "Missing X-IIoT-CSRF header."}, status_code=status.HTTP_403_FORBIDDEN
            )
        request.state.user = user
        return await call_next(request)

    return middleware


def current_user(request: Request) -> User:
    user: User | None = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in.")
    return user


def require(role: Role) -> Callable[[Request], User]:
    def check(request: Request) -> User:
        user = current_user(request)
        if not user.can(role):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"This needs the {role} role.")
        return user

    return check
