import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.core.exceptions import SearchUnavailableError
from app.db.repositories.search import FoundChunk, SearchRepository, SearchScope
from app.modules.providers.embedding import Embedder, EmbeddingUnavailableError
from app.modules.retrieval.fusion import reciprocal_rank_fusion

log = structlog.get_logger()

CANDIDATES = 30  # how many results each search contributes

SearchMode = Literal["hybrid", "dense", "sparse"]


@dataclass(frozen=True)
class Placement:
    """Where one of the two searches put a chunk."""

    rank: int  # from 1
    score: float


@dataclass(frozen=True)
class SearchHit:
    chunk: FoundChunk
    score: float  # of the fusion; only useful for comparing hits of the same search
    dense: Placement | None  # None: not among the candidates of this search
    sparse: Placement | None


@dataclass(frozen=True)
class SearchResult:
    hits: list[SearchHit]
    documents_not_searched: int


class RetrievalService:
    def __init__(self, *, session: Session, embedder: Embedder, config_hash: str) -> None:
        self._search = SearchRepository(session)
        self._embedder = embedder
        self._config_hash = config_hash

    def search(
        self,
        *,
        workspace_id: UUID,
        query: str,
        document_ids: Sequence[UUID] | None = None,
        mode: SearchMode = "hybrid",
        limit: int = 10,
    ) -> SearchResult:
        """The best chunks for a question. The caller checks that the user is a member."""
        started = time.monotonic()
        scope = SearchScope(workspace_id, self._config_hash, document_ids)
        dense = {} if mode == "sparse" else _places(self._dense(scope, query))
        sparse = (
            {} if mode == "dense" else _places(self._search.sparse(scope, query, limit=CANDIDATES))
        )
        scores = reciprocal_rank_fusion([list(dense), list(sparse)])
        best = list(scores)[:limit]
        chunks = self._search.load(scope, best)
        result = SearchResult(
            hits=[
                SearchHit(chunks[id_], scores[id_], dense.get(id_), sparse.get(id_))
                for id_ in best
                if id_ in chunks  # unless its document was deleted a moment ago
            ],
            documents_not_searched=self._search.count_not_searchable(scope),
        )
        # Without the question: logs must not contain what users ask.
        log.info(
            "search_finished",
            mode=mode,
            dense=len(dense),
            sparse=len(sparse),
            hits=len(result.hits),
            duration_ms=round((time.monotonic() - started) * 1000),
        )
        return result

    def _dense(self, scope: SearchScope, query: str) -> list[tuple[UUID, float]]:
        try:
            (embedding,) = self._embedder.embed([query])
        except EmbeddingUnavailableError as exc:
            # No silent fallback to words only: the results would be worse without a reason.
            raise SearchUnavailableError from exc
        return self._search.dense(scope, embedding, limit=CANDIDATES)


def _places(found: list[tuple[UUID, float]]) -> dict[UUID, Placement]:
    return {id_: Placement(rank, score) for rank, (id_, score) in enumerate(found, start=1)}
