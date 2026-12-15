import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.core.exceptions import RerankingDisabledError, SearchUnavailableError
from app.core.text import with_headings
from app.db.repositories.search import (
    DEFAULT_SPARSE_RANKING,
    FoundChunk,
    SearchRepository,
    SearchScope,
    SparseRanking,
)
from app.modules.providers.inference import Embedder, InferenceUnavailableError, Reranker
from app.modules.retrieval.fusion import reciprocal_rank_fusion

log = structlog.get_logger()

CANDIDATES = 30  # how many results each search contributes, and how many are reranked

SearchMode = Literal["hybrid", "dense", "sparse"]


@dataclass(frozen=True)
class Placement:
    """Where one step put a chunk."""

    rank: int  # from 1
    score: float


@dataclass(frozen=True)
class SearchHit:
    chunk: FoundChunk
    score: float  # of the fusion; only useful for comparing hits of the same search
    dense: Placement | None  # None: not among the candidates of this search
    sparse: Placement | None
    rerank: Placement | None  # None: without reranking


@dataclass(frozen=True)
class SearchResult:
    hits: list[SearchHit]
    documents_not_searched: int


class RetrievalService:
    def __init__(
        self,
        *,
        session: Session,
        embedder: Embedder,
        config_hash: str,
        reranker: Reranker | None = None,
    ) -> None:
        self._search = SearchRepository(session)
        self._embedder = embedder
        self._reranker = reranker
        self._config_hash = config_hash

    def search(
        self,
        *,
        workspace_id: UUID,
        query: str,
        document_ids: Sequence[UUID] | None = None,
        mode: SearchMode = "hybrid",
        rerank: bool = False,
        limit: int = 10,
        sparse_ranking: SparseRanking = DEFAULT_SPARSE_RANKING,
    ) -> SearchResult:
        """The best chunks for a question. The caller checks that the user is a member."""
        if rerank and self._reranker is None:
            raise RerankingDisabledError
        started = time.monotonic()
        scope = SearchScope(workspace_id, self._config_hash, document_ids)
        dense = {} if mode == "sparse" else _places(self._dense(scope, query))
        sparse = (
            {}
            if mode == "dense"
            else _places(
                self._search.sparse(scope, query, limit=CANDIDATES, ranking=sparse_ranking)
            )
        )
        scores = reciprocal_rank_fusion([list(dense), list(sparse)])
        best = list(scores)[: CANDIDATES if rerank else limit]
        chunks = self._search.load(scope, best)
        best = [id_ for id_ in best if id_ in chunks]  # a document may just have been deleted
        reranked: dict[UUID, Placement] = {}
        if rerank and best:
            reranked = _places(self._rerank(query, [chunks[id_] for id_ in best]))
            best = list(reranked)
        result = SearchResult(
            hits=[
                SearchHit(
                    chunks[id_], scores[id_], dense.get(id_), sparse.get(id_), reranked.get(id_)
                )
                for id_ in best[:limit]
            ],
            documents_not_searched=self._search.count_not_searchable(scope),
        )
        # Without the question: logs must not contain what users ask.
        log.info(
            "search_finished",
            mode=mode,
            rerank=rerank,
            sparse_ranking=sparse_ranking,
            dense=len(dense),
            sparse=len(sparse),
            hits=len(result.hits),
            duration_ms=round((time.monotonic() - started) * 1000),
        )
        return result

    def _dense(self, scope: SearchScope, query: str) -> list[tuple[UUID, float]]:
        try:
            (embedding,) = self._embedder.embed([query], "query")
        except InferenceUnavailableError as exc:
            # No silent fallback to words only: the results would be worse without a reason.
            raise SearchUnavailableError from exc
        return self._search.dense(scope, embedding, limit=CANDIDATES)

    def _rerank(self, query: str, chunks: list[FoundChunk]) -> list[tuple[UUID, float]]:
        assert self._reranker is not None  # noqa: S101 - search() has checked it
        texts = [with_headings(chunk.heading_path, chunk.content) for chunk in chunks]
        try:
            scores = self._reranker.score(query, texts)
        except InferenceUnavailableError as exc:
            raise SearchUnavailableError from exc
        # Of equal scores, the better one of the search before stays first.
        ids = (chunk.chunk_id for chunk in chunks)
        return sorted(zip(ids, scores, strict=True), key=lambda entry: -entry[1])


def _places(found: list[tuple[UUID, float]]) -> dict[UUID, Placement]:
    return {id_: Placement(rank, score) for rank, (id_, score) in enumerate(found, start=1)}
