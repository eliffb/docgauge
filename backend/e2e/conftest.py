"""Drives the running docgauge-e2e stack. See "End-to-end tests" in the README."""

import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest

from app.cli import DEV_PASSWORD

ROOT = Path(__file__).parents[2]
COMPOSE = [
    "docker",
    "compose",
    *("-f", str(ROOT / "docker-compose.yml")),
    *("-f", str(ROOT / "docker-compose.e2e.yml")),
]
API = "http://127.0.0.1:18000/api/v1"


def compose(*args: str, stdin: str | None = None) -> str:
    result = subprocess.run(  # noqa: S603 - fixed command, arguments come from the tests
        [*COMPOSE, *args], input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=90
    )
    assert result.returncode == 0, f"docker compose {args}: {result.stderr}"
    return result.stdout


def sql(query: str) -> str:
    return compose("exec", "-T", "postgres", "psql", "-U", "docgauge", "-qAt", "-c", query).strip()


def redis(*args: str) -> str:
    return compose("exec", "-T", "redis", "redis-cli", *args).strip()


def wait_until[T](check: Callable[[], T | None], *, seconds: float, what: str) -> T:
    """Poll until check returns something true, and return it."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.25)
    raise AssertionError(f"Timed out after {seconds} s waiting for: {what}")


class Api:
    def __init__(self, client: httpx2.Client, workspace_id: str) -> None:
        self._client = client
        self._workspace_id = workspace_id

    def request(self, method: str, path: str, **kwargs: Any) -> httpx2.Response:
        return self._client.request(method, path, **kwargs)

    def get(self, path: str) -> Any:
        response = self.request("GET", path)
        assert response.status_code == 200, response.text
        return response.json()

    def upload(self, content: bytes) -> dict[str, Any]:
        """The new document, including latest_job."""
        response = self.request(
            "POST",
            f"/workspaces/{self._workspace_id}/documents",
            files={"file": ("test.pdf", content, "application/pdf")},
        )
        assert response.status_code == 202, response.text
        document: dict[str, Any] = self.get(f"/documents/{response.json()['document']['id']}")
        return document

    def wait_for_status(self, document_id: str, status: str, *, seconds: float) -> dict[str, Any]:
        def check() -> dict[str, Any] | None:
            document: dict[str, Any] = self.get(f"/documents/{document_id}")
            return document if document["status"] == status else None

        return wait_until(check, seconds=seconds, what=f"document is {status}")

    def search(self, query: str, **options: Any) -> Any:
        response = self.request(
            "POST", f"/workspaces/{self._workspace_id}/search", json={"query": query, **options}
        )
        assert response.status_code == 200, response.text
        return response.json()

    def pages(self, document_id: str) -> list[dict[str, Any]]:
        pages: list[dict[str, Any]] = []
        next_page: int | None = 1
        while next_page is not None:
            body = self.get(f"/documents/{document_id}/pages?from_page={next_page}&limit=40")
            pages += body["items"]
            next_page = body["next_page"]
        return pages


def _is_ready() -> bool:
    try:
        return httpx2.get(f"{API}/health/ready").status_code == 200
    except httpx2.TransportError:
        return False


@pytest.fixture(scope="session")
def api() -> Iterator[Api]:
    wait_until(_is_ready, seconds=60, what="the docgauge-e2e stack to be ready")
    seeded = compose("exec", "-T", "api", "python", "-m", "app.cli", "seed-dev")
    values = dict(line.split(":", 1) for line in seeded.splitlines())
    login = httpx2.post(
        f"{API}/auth/login", json={"email": values["user"].strip(), "password": DEV_PASSWORD}
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    with httpx2.Client(base_url=API, headers=headers, timeout=30) as client:
        yield Api(client, values["workspace"].strip())


@pytest.fixture(autouse=True)
def all_services_running() -> Iterator[None]:
    """A test may stop services. The next one starts with a complete stack again."""
    yield
    compose("start", "redis", "worker")
