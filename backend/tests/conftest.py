import os
from collections.abc import Iterator

import pytest

# Set before app.main is imported. Real values (CI, shell) win over these defaults.
os.environ.setdefault(
    "DOCGAUGE_DATABASE_URL", "postgresql+psycopg://docgauge:docgauge@127.0.0.1:5432/docgauge"
)
os.environ.setdefault("DOCGAUGE_REDIS_URL", "redis://127.0.0.1:6379/0")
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
