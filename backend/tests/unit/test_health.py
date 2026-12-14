from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.health import get_checks


def _ok() -> None:
    return None


def _fail() -> None:
    raise ConnectionError("could not connect to secret-host")


def test_live_does_not_run_dependency_checks(app: FastAPI, client: TestClient) -> None:
    app.dependency_overrides[get_checks] = lambda: {"database": _fail}

    response = client.get("/api/v1/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_when_all_checks_pass(app: FastAPI, client: TestClient) -> None:
    app.dependency_overrides[get_checks] = lambda: {"database": _ok, "redis": _ok}

    response = client.get("/api/v1/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}


def test_ready_reports_the_failing_check_without_details(app: FastAPI, client: TestClient) -> None:
    app.dependency_overrides[get_checks] = lambda: {"database": _ok, "redis": _fail}

    response = client.get("/api/v1/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "checks": {"database": "ok", "redis": "unavailable"},
    }
    assert "secret-host" not in response.text
