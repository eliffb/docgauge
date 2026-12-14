from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Text, bindparam, delete, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.full_text import to_search_vector
from app.db.models import ChunkEmbedding1024, DocumentChunk, DocumentIndex, PipelineConfig


class IndexRepository:
    """For the worker, which acts on a job and not for a user."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def ensure_config(self, *, config_hash: str, config: dict[str, Any]) -> UUID:
        """The id of the stored configuration. Safe when several workers add the same one."""
        self._session.execute(
            pg_insert(PipelineConfig)
            .values(config_hash=config_hash, config=config)
            .on_conflict_do_nothing(index_elements=["config_hash"])
        )
        return self._session.scalars(
            select(PipelineConfig.id).where(PipelineConfig.config_hash == config_hash)
        ).one()

    def replace(
        self,
        *,
        document_id: UUID,
        pipeline_config_id: UUID,
        language: str,
        chunks: list[dict[str, Any]],
        embeddings: list[list[float]],
    ) -> None:
        """Every chunk needs a "search_text" and has one embedding.

        Indexes made with other configurations stay.
        """
        self._session.execute(
            delete(DocumentIndex).where(
                DocumentIndex.document_id == document_id,
                DocumentIndex.pipeline_config_id == pipeline_config_id,
            )
        )
        index_id = self._session.scalars(
            insert(DocumentIndex)
            .values(
                document_id=document_id, pipeline_config_id=pipeline_config_id, language=language
            )
            .returning(DocumentIndex.id)
        ).one()
        if not chunks:
            return
        ids = [uuid4() for _ in chunks]
        self._session.execute(
            insert(DocumentChunk).values(
                search_vector=to_search_vector(language, bindparam("search_text", type_=Text))
            ),
            [
                {"id": id_, "document_index_id": index_id, "chunk_index": number, **chunk}
                for number, (id_, chunk) in enumerate(zip(ids, chunks, strict=True))
            ],
        )
        self._session.execute(
            insert(ChunkEmbedding1024),
            [
                {"chunk_id": id_, "embedding": embedding}
                for id_, embedding in zip(ids, embeddings, strict=True)
            ],
        )
