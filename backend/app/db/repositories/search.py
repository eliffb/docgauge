from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import (
    Float,
    Select,
    Text,
    and_,
    cast,
    exists,
    func,
    literal,
    select,
    true,
    union_all,
)
from sqlalchemy.orm import Session

from app.db.full_text import to_any_word_query, to_search_vector
from app.db.models import (
    ChunkEmbedding1024,
    Document,
    DocumentChunk,
    DocumentIndex,
    PipelineConfig,
)

LANGUAGES = ("turkish", "english", "simple")
# How chunks that share words with the question are ordered. ts_rank counts how often the words
# occur; ts_rank_cd also wants them close together, which questions in plain language rarely are.
# BM25 adds what PostgreSQL lacks: a rare word counts more than a common one.
# ts_rank won on the evaluation set; see docs/adr/0011-retrieval-settings.md.
SparseRanking = Literal["ts_rank_cd", "ts_rank", "bm25"]
DEFAULT_SPARSE_RANKING: SparseRanking = "ts_rank"
# The usual BM25 constants: how fast repeating a word stops helping, and how much length matters.
BM25_K1 = 1.2
BM25_B = 0.75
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

    def sparse(
        self,
        scope: SearchScope,
        text: str,
        *,
        limit: int,
        ranking: SparseRanking = DEFAULT_SPARSE_RANKING,
    ) -> list[tuple[UUID, float]]:
        """(chunk id, score), best first. Only chunks that share a word with the text."""
        if ranking == "bm25":
            return self._bm25(scope, text, limit=limit)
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
        rank_function = func.ts_rank if ranking == "ts_rank" else func.ts_rank_cd
        rank = rank_function(DocumentChunk.search_vector, questions.c.words)
        query = (
            self._in_scope(select(DocumentChunk.id, rank), scope)
            .join(questions, questions.c.language == DocumentIndex.language)
            .where(DocumentChunk.search_vector.op("@@")(questions.c.words))
            .order_by(rank.desc(), *READING_ORDER)
            .limit(limit)
        )
        return [(row[0], row[1]) for row in self._session.execute(query)]

    def _bm25(self, scope: SearchScope, text: str, *, limit: int) -> list[tuple[UUID, float]]:
        """Okapi BM25 over the chunks in scope. The length of a chunk is its number of distinct
        stems, which a tsvector knows without counting.

        It reads every stem of every chunk in scope, so it suits an evaluation set, not a large
        workspace. Turning it on for everyone would need a precomputed table of word counts.
        """
        terms = union_all(
            *(
                select(
                    cast(literal(language), Text).label("language"),
                    func.unnest(
                        func.tsvector_to_array(to_search_vector(language, literal(text)))
                    ).label("term"),
                )
                for language in LANGUAGES
            )
        ).cte("terms")
        scoped = self._in_scope(
            select(
                DocumentChunk.id.label("id"),
                DocumentChunk.search_vector.label("vector"),
                DocumentIndex.language.label("language"),
                func.length(DocumentChunk.search_vector).label("length"),
                Document.id.label("document_id"),
                DocumentChunk.chunk_index.label("chunk_index"),
            ),
            scope,
        ).cte("scoped")
        stats = (
            select(func.count().label("n"), func.avg(scoped.c.length).label("average_length"))
            .select_from(scoped)
            .cte("stats")
        )
        stems = func.unnest(scoped.c.vector).table_valued("lexeme", "positions").lateral("stems")
        matches = (
            select(
                scoped.c.id,
                scoped.c.language,
                scoped.c.length,
                scoped.c.document_id,
                scoped.c.chunk_index,
                stems.c.lexeme.label("term"),
                # How often the word occurs. PostgreSQL keeps at most 256 positions per word.
                func.coalesce(func.array_length(stems.c.positions, 1), 1).label("count"),
            )
            .select_from(scoped)
            .join(stems, true())
            .join(
                terms, and_(terms.c.language == scoped.c.language, terms.c.term == stems.c.lexeme)
            )
            .cte("matches")
        )
        frequency = (
            select(matches.c.language, matches.c.term, func.count().label("chunks"))
            .group_by(matches.c.language, matches.c.term)
            .cte("frequency")
        )
        rarity = func.ln(1 + (stats.c.n - frequency.c.chunks + 0.5) / (frequency.c.chunks + 0.5))
        saturation = (matches.c.count * (BM25_K1 + 1)) / (
            matches.c.count
            + BM25_K1 * (1 - BM25_B + BM25_B * matches.c.length / stats.c.average_length)
        )
        score = cast(func.sum(rarity * saturation), Float)
        query = (
            select(matches.c.id, score)
            .select_from(matches)
            .join(
                frequency,
                and_(
                    frequency.c.language == matches.c.language,
                    frequency.c.term == matches.c.term,
                ),
            )
            .join(stats, true())
            .group_by(matches.c.id, matches.c.document_id, matches.c.chunk_index)
            .order_by(score.desc(), matches.c.document_id, matches.c.chunk_index)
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
