import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.session import get_engine

pytestmark = pytest.mark.integration


def test_ready_against_real_services(client: TestClient) -> None:
    response = client.get("/api/v1/health/ready")

    assert response.status_code == 200, response.text


def test_pgvector_is_available() -> None:
    with get_engine().connect() as connection:
        version = connection.scalar(
            text("SELECT default_version FROM pg_available_extensions WHERE name = 'vector'")
        )

    assert version is not None
