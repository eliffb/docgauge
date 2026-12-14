from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import Select, Text, cast, exists, func, literal, select, union_all
from sqlalchemy.orm import Session

from app.db.full_text import to_any_word_query
from app.db.models import (
    ChunkEmbedding1024,
    Document,
    DocumentChunk,
    DocumentIndex,
    PipelineConfig,
)

LANGUAGES = ("turkish", "english", "simple")
# For equal scores. Chunk ids are random and new after every processing, so sorting by them would
# give other results for the same document.
READING_ORDER = (Document.id, DocumentChunk.chunk_index)


@dataclass(frozen=True)
class SearchScope:
    """What may be searched. Every query applies it, so no result can come from elsewhere."""

    workspace_id: UUID  # the caller has checked that the user is a member
    config_hash: str  # vectors made with other settings cannot be compared
    document_ids: Sequence[UUID] | None = None  # None: all documents of the workspace


@dataclass(frozen=True)
class FoundChunk:
    chunk_id: UUID
    document_id: UUID
    filename: str
    content: str
    heading_path: list[str]
    page_start: int
    page_end: int


class SearchRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def dense(
        self, scope: SearchScope, embedding: list[float], *, limit: int
    ) -> list[tuple[UUID, float]]:
        """(chunk id, cosine similarity), most similar first."""
        distance = ChunkEmbedding1024.embedding.cosine_distance(embedding)
        query = (
            self._in_scope(select(DocumentChunk.id, 1 - distance), scope)
            .join(ChunkEmbedding1024, ChunkEmbedding1024.chunk_id == DocumentChunk.id)
            .order_by(distance, *READING_ORDER)
            .limit(limit)
        )
        return [(row[0], row[1]) for row in self._session.execute(query)]

    def sparse(self, scope: SearchScope, text: str, *, limit: int) -> list[tuple[UUID, float]]:
        """(chunk id, ts_rank_cd), best first. Only chunks that share a word with the text.

        This is not BM25: PostgreSQL does not know that a rare word says more than a common one.
        """
        # The question is prepared once per language and not once per chunk.
        questions = union_all(
            *(
                select(
                    cast(literal(language), Text).label("language"),
                    to_any_word_query(language, text).scalar_subquery().label("words"),
                )
                for language in LANGUAGES
            )
        ).cte("questions", nesting=True)
        rank = func.ts_rank_cd(DocumentChunk.search_vector, questions.c.words)
        query = (
            self._in_scope(select(DocumentChunk.id, rank), scope)
            .join(questions, questions.c.language == DocumentIndex.language)
            .where(DocumentChunk.search_vector.op("@@")(questions.c.words))
            .order_by(rank.desc(), *READING_ORDER)
            .limit(limit)
        )
        return [(row[0], row[1]) for row in self._session.execute(query)]

    def load(self, scope: SearchScope, chunk_ids: Sequence[UUID]) -> dict[UUID, FoundChunk]:
        query = self._in_scope(
            select(
                DocumentChunk.id.label("chunk_id"),
                Document.id.label("document_id"),
                Document.filename,
                DocumentChunk.content,
                DocumentChunk.heading_path,
                DocumentChunk.page_start,
                DocumentChunk.page_end,
            ),
            scope,
        ).where(DocumentChunk.id.in_(chunk_ids))
        rows = self._session.execute(query).mappings()
        return {row["chunk_id"]: FoundChunk(**row) for row in rows}

    def count_not_searchable(self, scope: SearchScope) -> int:
        """Documents without an index for these settings: not processed yet, failed or outdated."""
        indexed = exists().where(
            DocumentIndex.document_id == Document.id,
            DocumentIndex.pipeline_config_id == PipelineConfig.id,
            PipelineConfig.config_hash == scope.config_hash,
        )
        query = (
            select(func.count())
            .select_from(Document)
            .where(Document.workspace_id == scope.workspace_id, ~indexed)
        )
        if scope.document_ids is not None:
            query = query.where(Document.id.in_(scope.document_ids))
        return self._session.scalars(query).one()

    def _in_scope(
        self, query: Select[*tuple[Any, ...]], scope: SearchScope
    ) -> Select[*tuple[Any, ...]]:
        query = (
            query.select_from(DocumentChunk)
            .join(DocumentIndex, DocumentIndex.id == DocumentChunk.document_index_id)
            .join(PipelineConfig, PipelineConfig.id == DocumentIndex.pipeline_config_id)
            .join(Document, Document.id == DocumentIndex.document_id)
            .where(
                Document.workspace_id == scope.workspace_id,
                PipelineConfig.config_hash == scope.config_hash,
            )
        )
        if scope.document_ids is not None:
            query = query.where(Document.id.in_(scope.document_ids))
        return query
