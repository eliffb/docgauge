"""The models that the service runs.

Embedding model: one vector per text, made without knowing the question. Fast to compare.
Reranker: reads the question together with a text and says how well they fit. Better, but it has
to run again for every question and every text.
"""

import hashlib
import math
import re
from collections.abc import Callable
from threading import Lock
from typing import Any, Literal, Protocol

Device = Literal["cpu", "cuda"]
# Some models, such as Qwen3-Embedding, expect an instruction before a question but not before
# the texts they search. Models without such prompts treat both the same.
TextKind = Literal["query", "document"]

FAKE = "fake"
FAKE_DIMENSIONS = 1024
# Larger batches were a third slower on a CPU, because short texts are padded to the longest one.
BATCH_SIZE: dict[Device, int] = {"cpu": 1, "cuda": 32}
# Question and text together. A chunk has about 300 tokens and at most 800.
RERANKER_MAX_TOKENS = 1024

# One call uses the whole processor, so two at once would only slow each other down.
_lock = Lock()


class EmbeddingModel(Protocol):
    def embed(self, texts: list[str], kind: TextKind = "document") -> list[list[float]]:
        """Vectors of length 1."""
        ...


class Reranker(Protocol):
    def score(self, query: str, texts: list[str]) -> list[float]:
        """Between 0 and 1. Higher is better."""
        ...


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


class FakeEmbeddingModel:
    """For tests: no download, instant, and texts with common words get similar vectors."""

    def embed(self, texts: list[str], kind: TextKind = "document") -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * FAKE_DIMENSIONS
        for word in _words(text) or [""]:
            digest = hashlib.sha256(word.encode()).digest()
            vector[int.from_bytes(digest[:4]) % FAKE_DIMENSIONS] += 1
        length = math.sqrt(sum(value * value for value in vector))
        return [value / length for value in vector]


class FakeReranker:
    """For tests: the share of the words of the question that the text contains."""

    def score(self, query: str, texts: list[str]) -> list[float]:
        wanted = set(_words(query))
        return [len(wanted & set(_words(text))) / max(len(wanted), 1) for text in texts]


def _split(model_id: str) -> tuple[str, str]:
    name, _, revision = model_id.partition("@")
    if not (name and revision):
        raise ValueError(f"A model must be given as name@revision, not {model_id!r}")
    return name, revision


def _load(
    model_class: Callable[..., Any],
    name: str,
    revision: str,
    *,
    device: Device,
    cache_dir: str | None,
) -> Any:
    options: dict[str, Any] = {"revision": revision, "cache_folder": cache_dir, "device": device}
    if device == "cuda":
        # Half the memory and twice the speed. On a CPU it would be slower.
        options["model_kwargs"] = {"dtype": "float16"}
    try:
        # A fixed revision never changes. Without this, every start asks Hugging Face about the
        # files, and takes over a minute when there is no connection.
        return model_class(name, local_files_only=True, **options)
    except OSError:
        return model_class(name, **options)


class SentenceTransformerModel:
    def __init__(self, model_id: str, *, device: Device, cache_dir: str | None) -> None:
        name, revision = _split(model_id)
        from sentence_transformers import SentenceTransformer

        self._model = _load(SentenceTransformer, name, revision, device=device, cache_dir=cache_dir)
        self._batch_size = BATCH_SIZE[device]

    def embed(self, texts: list[str], kind: TextKind = "document") -> list[list[float]]:
        # The prompts come with the model, in config_sentence_transformers.json.
        prompt_name = kind if self._model.prompts.get(kind) else None
        with _lock:
            vectors = self._model.encode(
                texts,
                prompt_name=prompt_name,
                batch_size=self._batch_size,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        result: list[list[float]] = vectors.tolist()
        return result


class CrossEncoderReranker:
    def __init__(self, model_id: str, *, device: Device, cache_dir: str | None) -> None:
        name, revision = _split(model_id)
        from sentence_transformers import CrossEncoder

        self._model = _load(CrossEncoder, name, revision, device=device, cache_dir=cache_dir)
        self._model.max_length = RERANKER_MAX_TOKENS
        self._batch_size = BATCH_SIZE[device]

    def score(self, query: str, texts: list[str]) -> list[float]:
        with _lock:
            scores = self._model.predict(
                [(query, text) for text in texts],
                batch_size=self._batch_size,
                show_progress_bar=False,
            )
        result: list[float] = scores.tolist()
        return result


def load_embedding_model(
    model_id: str, *, device: Device = "cpu", cache_dir: str | None = None
) -> EmbeddingModel:
    """model_id is "fake", or a Hugging Face model as "name@revision"."""
    if model_id == FAKE:
        return FakeEmbeddingModel()
    return SentenceTransformerModel(model_id, device=device, cache_dir=cache_dir)


def load_reranker(
    model_id: str, *, device: Device = "cpu", cache_dir: str | None = None
) -> Reranker:
    if model_id == FAKE:
        return FakeReranker()
    return CrossEncoderReranker(model_id, device=device, cache_dir=cache_dir)
