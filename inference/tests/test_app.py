import math
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import MAX_TEXT_CHARS, MAX_TEXTS, create_app
from app.models import (
    FAKE_DIMENSIONS,
    SentenceTransformerModel,
    load_embedding_model,
    load_reranker,
)


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app("fake", "fake")) as client:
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
    assert client.post("/rerank", json={"query": "x", "texts": texts}).status_code == 422


def test_reranks_in_order(client: TestClient) -> None:
    body = {"query": "İstanbul geliri", "texts": ["Hava güzel", "İstanbul geliri arttı"]}

    assert client.post("/rerank", json=body).json() == {"model": "fake", "scores": [0, 1]}


def test_the_reranker_is_optional() -> None:
    with TestClient(create_app("fake")) as client:
        assert client.post("/embed", json={"texts": ["x"]}).status_code == 200
        assert client.post("/rerank", json={"query": "x", "texts": ["x"]}).status_code == 404
        assert client.get("/health").json() == {
            "embedding_model": "fake",
            "reranker_model": None,
            "device": "cpu",
        }


@pytest.mark.parametrize("model_id", ["BAAI/bge-m3", "BAAI/bge-m3@", "@abc"])
def test_a_model_without_a_fixed_revision_is_refused(model_id: str) -> None:
    with pytest.raises(ValueError, match="name@revision"):
        load_embedding_model(model_id)
    with pytest.raises(ValueError, match="name@revision"):
        load_reranker(model_id)


def test_questions_and_texts_are_told_apart(client: TestClient) -> None:
    for kind in ["query", "document"]:
        assert client.post("/embed", json={"texts": ["x"], "kind": kind}).status_code == 200
    assert client.post("/embed", json={"texts": ["x"], "kind": "question"}).status_code == 422


class Vectors(list[list[float]]):
    """What encode returns: an array with tolist()."""

    def tolist(self) -> list[list[float]]:
        return list(self)


class RecordingModel:
    """Stands in for a SentenceTransformer, which would need a download."""

    def __init__(self, prompts: dict[str, str]) -> None:
        self.prompts = prompts
        self.prompt_names: list[str | None] = []

    def encode(self, texts: list[str], *, prompt_name: str | None, **_: object) -> Any:
        self.prompt_names.append(prompt_name)
        return Vectors([[0.0, 1.0] for _ in texts])


@pytest.mark.parametrize(
    ("prompts", "expected"),
    [
        ({"query": "Instruct: ...\nQuery:", "document": ""}, ["query", None]),  # Qwen3-Embedding
        ({}, [None, None]),  # bge-m3 has no prompts
    ],
)
def test_a_question_gets_the_prompt_of_its_model(
    prompts: dict[str, str], expected: list[str | None]
) -> None:
    model = SentenceTransformerModel.__new__(SentenceTransformerModel)
    model._model = RecordingModel(prompts)
    model._batch_size = 1

    model.embed(["Kaç gün?"], "query")
    model.embed(["Metin"], "document")

    assert model._model.prompt_names == expected
