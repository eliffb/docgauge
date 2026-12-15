"""Clients for the service in /inference."""

import time
from collections.abc import Sequence
from typing import Any, Literal, Protocol

import httpx2
import structlog
from pydantic import BaseModel

log = structlog.get_logger()

# The size of chunk_embeddings_1024. A model with another size needs another table.
DIMENSIONS = 1024
# A text takes up to a second on a CPU. The limit only catches a service that hangs, and
# must stay below the lease of a job.
TIMEOUT_SECONDS = 60
CONNECT_TIMEOUT_SECONDS = 5
# Short interruptions, such as a restart, must not throw away minutes of OCR.
RETRY_DELAYS = (1, 2, 4, 8, 15)


class InferenceUnavailableError(Exception):
    """The service cannot be reached or does not answer. Trying again later may help."""


# Some models expect an instruction before a question, but not before the texts they search.
TextKind = Literal["query", "document"]


class Embedder(Protocol):
    def embed(self, texts: list[str], kind: TextKind = "document") -> list[list[float]]:
        """One vector of length 1 per text, in the same order."""
        ...


class Reranker(Protocol):
    def score(self, query: str, texts: list[str]) -> list[float]:
        """How well each text fits the question, from 0 to 1, in the same order."""
        ...


class InferenceClient:
    def __init__(
        self,
        *,
        url: str,
        timeout_seconds: float = TIMEOUT_SECONDS,
        retry_delays: Sequence[float] = RETRY_DELAYS,
        transport: httpx2.BaseTransport | None = None,
    ) -> None:
        self._url = url
        self._timeout = httpx2.Timeout(timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS)
        self._retry_delays = retry_delays
        self._transport = transport  # only for tests

    def post[T: BaseModel](self, path: str, body: dict[str, Any], answer: type[T]) -> T:
        response = self._post(path, body)
        response.raise_for_status()
        return answer.model_validate_json(response.content)

    def _post(self, path: str, body: dict[str, Any]) -> httpx2.Response:
        for delay in (*self._retry_delays, None):
            try:
                with httpx2.Client(timeout=self._timeout, transport=self._transport) as client:
                    return client.post(f"{self._url}{path}", json=body)
            except httpx2.TimeoutException as exc:
                raise InferenceUnavailableError from exc
            except httpx2.TransportError as exc:
                if delay is None:
                    raise InferenceUnavailableError from exc
                log.warning("inference_retry", delay=delay)
                time.sleep(delay)
        raise AssertionError  # the last round always returns or raises


def _check_model(expected: str, actual: str) -> None:
    if actual != expected:
        raise RuntimeError(f"Expected model {expected}, the service runs {actual}")


class _Embeddings(BaseModel):
    model: str
    embeddings: list[list[float]]


class InferenceEmbedder:
    def __init__(self, client: InferenceClient, *, model: str) -> None:
        self._client = client
        self._model = model

    def embed(self, texts: list[str], kind: TextKind = "document") -> list[list[float]]:
        answer = self._client.post("/embed", {"texts": texts, "kind": kind}, _Embeddings)
        # Vectors of two models look alike but cannot be compared. Saving them under the wrong
        # name would silently ruin every search.
        _check_model(self._model, answer.model)
        if [len(vector) for vector in answer.embeddings] != [DIMENSIONS] * len(texts):
            raise RuntimeError("The service returned vectors of an unexpected number or size")
        return answer.embeddings


class _Scores(BaseModel):
    model: str
    scores: list[float]


class InferenceReranker:
    def __init__(self, client: InferenceClient, *, model: str) -> None:
        self._client = client
        self._model = model

    def score(self, query: str, texts: list[str]) -> list[float]:
        answer = self._client.post("/rerank", {"query": query, "texts": texts}, _Scores)
        _check_model(self._model, answer.model)
        if len(answer.scores) != len(texts):
            raise RuntimeError("The service returned an unexpected number of scores")
        return answer.scores
