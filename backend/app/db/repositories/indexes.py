from typing import Any
from uuid import UUID

from sqlalchemy import delete, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import DocumentChunk, DocumentIndex, PipelineConfig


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
        self, *, document_id: UUID, pipeline_config_id: UUID, chunks: list[dict[str, Any]]
    ) -> None:
        """Indexes of the document that were made with other configurations stay."""
        self._session.execute(
            delete(DocumentIndex).where(
                DocumentIndex.document_id == document_id,
                DocumentIndex.pipeline_config_id == pipeline_config_id,
            )
        )
        index_id = self._session.scalars(
            insert(DocumentIndex)
            .values(document_id=document_id, pipeline_config_id=pipeline_config_id)
            .returning(DocumentIndex.id)
        ).one()
        if chunks:
            self._session.execute(
                insert(DocumentChunk),
                [
                    {"document_index_id": index_id, "chunk_index": number, **chunk}
                    for number, chunk in enumerate(chunks)
                ],
            )
