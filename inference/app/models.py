"""The embedding models. Every model returns vectors of length 1."""

import hashlib
import math
import re
from functools import partial
from threading import Lock
from typing import Protocol

FAKE = "fake"
FAKE_DIMENSIONS = 1024


class EmbeddingModel(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class FakeModel:
    """For tests: no download, instant, and texts with common words get similar vectors."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * FAKE_DIMENSIONS
        for word in re.findall(r"\w+", text.casefold()) or [""]:
            digest = hashlib.sha256(word.encode()).digest()
            vector[int.from_bytes(digest[:4]) % FAKE_DIMENSIONS] += 1
        length = math.sqrt(sum(value * value for value in vector))
        return [value / length for value in vector]


class SentenceTransformerModel:
    def __init__(self, name: str, revision: str, *, cache_dir: str | None) -> None:
        from sentence_transformers import SentenceTransformer

        load = partial(
            SentenceTransformer, name, revision=revision, cache_folder=cache_dir, device="cpu"
        )
        try:
            # A fixed revision never changes. Without this, every start asks Hugging Face about
            # the files, and takes over a minute when there is no connection.
            self._model = load(local_files_only=True)
        except OSError:
            self._model = load()
        # One call already uses all cores, so two at once would only slow each other down.
        self._lock = Lock()

    def embed(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            vectors = self._model.encode(
                texts,
                batch_size=1,  # larger batches were a third slower on a CPU
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        result: list[list[float]] = vectors.tolist()
        return result


def load_model(model_id: str, *, cache_dir: str | None = None) -> EmbeddingModel:
    """model_id is "fake", or a Hugging Face model as "name@revision"."""
    if model_id == FAKE:
        return FakeModel()
    name, separator, revision = model_id.partition("@")
    if not (name and separator and revision):
        raise ValueError(f"EMBEDDING_MODEL must look like name@revision, not {model_id!r}")
    return SentenceTransformerModel(name, revision, cache_dir=cache_dir)
