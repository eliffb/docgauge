import time
from collections.abc import Sequence
from typing import Protocol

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


class EmbeddingUnavailableError(Exception):
    """The service cannot be reached or does not answer. Trying again later may help."""


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]:
        """One vector of length 1 per text, in the same order."""
        ...


class _Answer(BaseModel):
    model: str
    embeddings: list[list[float]]


class InferenceEmbedder:
    """Uses the service in /inference."""

    def __init__(
        self,
        *,
        url: str,
        model: str,
        timeout_seconds: float = TIMEOUT_SECONDS,
        retry_delays: Sequence[float] = RETRY_DELAYS,
        transport: httpx2.BaseTransport | None = None,
    ) -> None:
        self._url = url
        self._model = model
        self._timeout = httpx2.Timeout(timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS)
        self._retry_delays = retry_delays
        self._transport = transport  # only for tests

    def embed(self, texts: list[str]) -> list[list[float]]:
        response = self._post({"texts": texts})
        response.raise_for_status()
        answer = _Answer.model_validate_json(response.content)
        # Vectors of two models look alike but cannot be compared. Saving them under the wrong
        # name would silently ruin every search.
        if answer.model != self._model:
            raise RuntimeError(f"Expected model {self._model}, the service runs {answer.model}")
        if [len(vector) for vector in answer.embeddings] != [DIMENSIONS] * len(texts):
            raise RuntimeError("The service returned vectors of an unexpected number or size")
        return answer.embeddings

    def _post(self, body: dict[str, list[str]]) -> httpx2.Response:
        for delay in (*self._retry_delays, None):
            try:
                with httpx2.Client(timeout=self._timeout, transport=self._transport) as client:
                    return client.post(f"{self._url}/embed", json=body)
            except httpx2.TimeoutException as exc:
                raise EmbeddingUnavailableError from exc
            except httpx2.TransportError as exc:
                if delay is None:
                    raise EmbeddingUnavailableError from exc
                log.warning("embedding_retry", delay=delay)
                time.sleep(delay)
        raise AssertionError  # the last round always returns or raises
