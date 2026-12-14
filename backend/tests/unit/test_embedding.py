import json
import time
from collections.abc import Callable

import httpx2
import pytest

from app.modules.providers.embedding import (
    DIMENSIONS,
    RETRY_DELAYS,
    EmbeddingUnavailableError,
    InferenceEmbedder,
)

VECTOR = [1.0] + [0.0] * (DIMENSIONS - 1)
Handler = Callable[[httpx2.Request], httpx2.Response]


@pytest.fixture(autouse=True)
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    delays: list[float] = []
    monkeypatch.setattr(time, "sleep", delays.append)
    return delays


def embedder(handler: Handler) -> InferenceEmbedder:
    return InferenceEmbedder(
        url="http://inference", model="m@1", transport=httpx2.MockTransport(handler)
    )


def answer(model: str, *vectors: list[float]) -> Handler:
    return lambda _: httpx2.Response(200, json={"model": model, "embeddings": list(vectors)})


def test_sends_the_texts_and_returns_the_vectors() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "http://inference/embed"
        assert json.loads(request.content) == {"texts": ["bir", "iki"]}
        return answer("m@1", VECTOR, VECTOR)(request)

    assert embedder(handler).embed(["bir", "iki"]) == [VECTOR, VECTOR]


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

    with pytest.raises(EmbeddingUnavailableError):
        embedder(refuse).embed(["x"])
    assert tuple(slept) == RETRY_DELAYS


def test_a_service_that_hangs_is_not_asked_again(slept: list[float]) -> None:
    def hang(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("too slow")

    with pytest.raises(EmbeddingUnavailableError):
        embedder(hang).embed(["x"])
    assert slept == []


def test_a_waiting_user_gets_an_error_at_once(slept: list[float]) -> None:
    def refuse(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    impatient = InferenceEmbedder(
        url="http://inference",
        model="m@1",
        retry_delays=(),
        transport=httpx2.MockTransport(refuse),
    )
    with pytest.raises(EmbeddingUnavailableError):
        impatient.embed(["x"])
    assert slept == []
