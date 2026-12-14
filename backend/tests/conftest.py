import os
from collections.abc import Iterator

import pytest
from sqlalchemy.engine import make_url

# Set before app.main is imported. Real values (CI, shell) win over these defaults.
_configured = make_url(
    os.environ.get(
        "DOCGAUGE_DATABASE_URL",
        "postgresql+psycopg://docgauge:docgauge@127.0.0.1:5432/docgauge",
    )
)
# Tests never touch the configured database, only "<name>_test" next to it.
TEST_DATABASE_URL = _configured.set(database=f"{_configured.database}_test")
os.environ["DOCGAUGE_DATABASE_URL"] = TEST_DATABASE_URL.render_as_string(hide_password=False)
os.environ.setdefault("DOCGAUGE_REDIS_URL", "redis://127.0.0.1:6379/0")
os.environ["DOCGAUGE_JWT_SECRET"] = "test-secret-that-is-at-least-32-characters"
os.environ["DOCGAUGE_ENVIRONMENT"] = "test"

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
