import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker
from typer.testing import CliRunner

from app.api.v1.auth import get_login_throttle
from app.cli import cli
from app.config import get_settings
from app.core.redis import connect, get_redis
from app.db.models import User
from app.modules.auth import passwords
from app.modules.auth.throttle import MAX_PER_ACCOUNT, WINDOW_SECONDS, LoginThrottle

pytestmark = pytest.mark.integration

PASSWORD = "correct horse battery"
MakeUser = Callable[[], User]


@pytest.fixture(autouse=True)
def throttle(app: FastAPI) -> LoginThrottle:
    """Counters of its own for every test."""
    throttle = LoginThrottle(get_redis(), prefix=f"test:{uuid4()}")
    app.dependency_overrides[get_login_throttle] = lambda: throttle
    return throttle


@pytest.fixture
def user(db: Session, make_user: MakeUser) -> User:
    user = make_user()
    user.password_hash = passwords.hash_password(PASSWORD)
    db.flush()
    return user


def login(client: TestClient, email: str, password: str = PASSWORD) -> Response:
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def test_token_from_login_works(client: TestClient, user: User) -> None:
    response = login(client, user.email.upper())

    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    me = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["email"] == user.email


def test_every_failure_looks_the_same(
    client: TestClient, user: User, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked: list[str] = []
    verify = PasswordHasher.verify

    def spy(self: PasswordHasher, hash: str, password: str) -> bool:
        checked.append(hash)
        return verify(self, hash, password)

    monkeypatch.setattr(PasswordHasher, "verify", spy)
    without_password = make_user()

    responses = [
        login(client, user.email, "wrong password"),
        login(client, "nobody@example.com"),
        login(client, without_password.email),
        login(client, without_password.email, "no account has this password"),
    ]

    assert {r.status_code for r in responses} == {401}
    assert len({r.text for r in responses}) == 1
    assert len(checked) == 4  # the slow part ran every time, so timing tells nothing either


def test_guessing_is_stopped_and_the_right_password_does_not_help(
    client: TestClient, user: User
) -> None:
    for _ in range(MAX_PER_ACCOUNT):
        assert login(client, user.email, "wrong password").status_code == 401

    blocked = login(client, user.email)

    assert (blocked.status_code, blocked.json()["code"]) == (429, "too_many_logins")
    assert 0 < int(blocked.headers["Retry-After"]) <= WINDOW_SECONDS


def test_success_resets_the_counter(client: TestClient, user: User) -> None:
    for _ in range(2):
        for _ in range(MAX_PER_ACCOUNT - 1):
            assert login(client, user.email, "wrong password").status_code == 401
        assert login(client, user.email).status_code == 200


def test_parallel_guesses_cannot_pass_the_limit(
    app: FastAPI, sessions: sessionmaker[Session]
) -> None:
    with TestClient(app) as client, ThreadPoolExecutor(10) as pool:
        codes = list(
            pool.map(lambda _: login(client, "a@example.com", "wrong").status_code, range(30))
        )

    assert (codes.count(401), codes.count(429)) == (MAX_PER_ACCOUNT, 30 - MAX_PER_ACCOUNT)


def test_login_works_while_redis_is_down(app: FastAPI, client: TestClient, user: User) -> None:
    unreachable = connect("redis://127.0.0.1:1")
    app.dependency_overrides[get_login_throttle] = lambda: LoginThrottle(unreachable)

    started = time.monotonic()
    assert login(client, user.email).status_code == 200
    assert time.monotonic() - started < 5
    assert login(client, user.email, "wrong password").status_code == 401


def test_old_hash_is_upgraded_at_login(client: TestClient, db: Session, user: User) -> None:
    old = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)
    user.password_hash = old
    db.flush()

    assert login(client, user.email).status_code == 200

    db.refresh(user)
    assert user.password_hash != old
    assert login(client, user.email).status_code == 200


def test_rejected_login_request_does_not_repeat_the_password(client: TestClient) -> None:
    response = login(client, "not-an-email", "my-secret-password")

    assert response.status_code == 422
    assert "my-secret-password" not in response.text


def test_accounts_from_the_command_line(
    client: TestClient, sessions: sessionmaker[Session]
) -> None:
    def run(*args: str, password: str) -> int:
        return CliRunner().invoke(cli, args, input=f"{password}\n{password}\n").exit_code

    assert run("create-user", "new@example.com", password="too short") == 1
    assert run("create-user", "new@example.com", password=PASSWORD) == 0
    assert run("create-user", "NEW@example.com", password=PASSWORD) == 1
    token = login(client, "new@example.com").json()["access_token"]
    me = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert [workspace["role"] for workspace in me["workspaces"]] == ["owner"]

    changed = "another long password"
    assert run("set-password", "new@example.com", password=changed) == 0
    assert login(client, "new@example.com").status_code == 401
    assert login(client, "new@example.com", changed).status_code == 200


def test_client_address_is_only_taken_from_our_web_server(
    client: TestClient, throttle: LoginThrottle, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "s" * 32
    monkeypatch.setattr(get_settings(), "proxy_secret", SecretStr(secret))
    seen: list[str] = []
    monkeypatch.setattr(throttle, "start_attempt", lambda _, address: seen.append(address))

    for headers in (
        {"X-Client-Address": "203.0.113.7", "X-Proxy-Secret": secret},
        {"X-Client-Address": "203.0.113.7", "X-Proxy-Secret": "wrong"},
        {"X-Client-Address": "203.0.113.7"},
        {"X-Client-Address": "not an address", "X-Proxy-Secret": secret},
    ):
        body = {"email": "a@example.com", "password": "x"}
        client.post("/api/v1/auth/login", json=body, headers=headers)

    assert seen == ["203.0.113.7", "testclient", "testclient", "testclient"]
