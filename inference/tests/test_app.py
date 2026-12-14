import math
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import MAX_TEXT_CHARS, MAX_TEXTS, create_app
from app.models import FAKE_DIMENSIONS, load_model


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app("fake")) as client:
        yield client


def similarity(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_embeds_in_order(client: TestClient) -> None:
    texts = ["İstanbul geliri arttı", "Hava güzel", "Geliri en çok artan şube İstanbul"]

    body = client.post("/embed", json={"texts": texts}).json()

    assert body["model"] == "fake"
    first, second, third = body["embeddings"]
    assert len(first) == FAKE_DIMENSIONS
    assert math.isclose(similarity(first, first), 1)
    assert similarity(first, third) > similarity(first, second)


@pytest.mark.parametrize("texts", [[], [""], ["x"] * (MAX_TEXTS + 1), ["x" * (MAX_TEXT_CHARS + 1)]])
def test_refuses_requests_that_are_empty_or_too_large(client: TestClient, texts: list[str]) -> None:
    assert client.post("/embed", json={"texts": texts}).status_code == 422


def test_health_names_the_model(client: TestClient) -> None:
    assert client.get("/health").json() == {"model": "fake"}


@pytest.mark.parametrize("model_id", ["BAAI/bge-m3", "BAAI/bge-m3@", "@abc"])
def test_a_model_without_a_fixed_revision_is_refused(model_id: str) -> None:
    with pytest.raises(ValueError, match="name@revision"):
        load_model(model_id)
