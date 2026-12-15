import json
import time
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from app.modules.providers.inference import (
    DIMENSIONS,
    RETRY_DELAYS,
    InferenceClient,
    InferenceEmbedder,
    InferenceReranker,
    InferenceUnavailableError,
)

VECTOR = [1.0] + [0.0] * (DIMENSIONS - 1)
Handler = Callable[[httpx2.Request], httpx2.Response]


@pytest.fixture(autouse=True)
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    delays: list[float] = []
    monkeypatch.setattr(time, "sleep", delays.append)
    return delays


def embedder(handler: Handler) -> InferenceEmbedder:
    return InferenceEmbedder(client(handler), model="m@1")


def client(handler: Handler, **options: Any) -> InferenceClient:
    return InferenceClient(
        url="http://inference", transport=httpx2.MockTransport(handler), **options
    )


def answer(model: str, *vectors: list[float]) -> Handler:
    return lambda _: httpx2.Response(200, json={"model": model, "embeddings": list(vectors)})


def test_sends_the_texts_and_returns_the_vectors() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "http://inference/embed"
        assert json.loads(request.content) == {"texts": ["bir", "iki"], "kind": "document"}
        return answer("m@1", VECTOR, VECTOR)(request)

    assert embedder(handler).embed(["bir", "iki"]) == [VECTOR, VECTOR]


def test_a_question_is_sent_as_a_query() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert json.loads(request.content) == {"texts": ["kaç gün?"], "kind": "query"}
        return answer("m@1", VECTOR)(request)

    assert embedder(handler).embed(["kaç gün?"], "query") == [VECTOR]


@pytest.mark.parametrize(
    ("handler", "message"),
    [
        (answer("m@2", VECTOR), "Expected model m@1"),
        (answer("m@1"), "unexpected number or size"),
        (answer("m@1", [1.0]), "unexpected number or size"),
    ],
)
def test_wrong_vectors_are_never_accepted(handler: Handler, message: str) -> None:
    with pytest.raises(RuntimeError, match=message):
        embedder(handler).embed(["x"])


def test_survives_a_restart_of_the_service(slept: list[float]) -> None:
    problems = [httpx2.ConnectError("refused"), httpx2.RemoteProtocolError("cut off")]

    def handler(request: httpx2.Request) -> httpx2.Response:
        if problems:
            raise problems.pop(0)
        return answer("m@1", VECTOR)(request)

    assert embedder(handler).embed(["x"]) == [VECTOR]
    assert slept == [1, 2]


def test_gives_up_in_the_end(slept: list[float]) -> None:
    def refuse(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    with pytest.raises(InferenceUnavailableError):
        embedder(refuse).embed(["x"])
    assert tuple(slept) == RETRY_DELAYS


def test_a_service_that_hangs_is_not_asked_again(slept: list[float]) -> None:
    def hang(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("too slow")

    with pytest.raises(InferenceUnavailableError):
        embedder(hang).embed(["x"])
    assert slept == []


def test_a_waiting_user_gets_an_error_at_once(slept: list[float]) -> None:
    def refuse(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    impatient = InferenceEmbedder(client(refuse, retry_delays=()), model="m@1")
    with pytest.raises(InferenceUnavailableError):
        impatient.embed(["x"])
    assert slept == []


def test_reranker_sends_the_question_and_checks_the_answer() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "http://inference/rerank"
        assert json.loads(request.content) == {"query": "soru", "texts": ["bir", "iki"]}
        return httpx2.Response(200, json={"model": "r@1", "scores": [0.1, 0.9]})

    assert InferenceReranker(client(handler), model="r@1").score("soru", ["bir", "iki"]) == [
        0.1,
        0.9,
    ]
    with pytest.raises(RuntimeError, match="Expected model r@2"):
        InferenceReranker(client(handler), model="r@2").score("soru", ["bir", "iki"])


def test_missing_scores_are_never_accepted() -> None:
    reranker = InferenceReranker(
        client(lambda _: httpx2.Response(200, json={"model": "r@1", "scores": [0.1]})), model="r@1"
    )
    with pytest.raises(RuntimeError, match="unexpected number"):
        reranker.score("soru", ["bir", "iki"])
