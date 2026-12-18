from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, delete, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentPage, ProcessingJob, WorkspaceMember


class DocumentRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_for_user(self, *, document_id: UUID, user_id: UUID) -> Document | None:
        """None both when the document is missing and when the user may not see it.

        There is deliberately no lookup by id alone, so API code cannot forget the check.
        """
        return self._session.scalar(
            select(Document)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Document.workspace_id)
            .where(Document.id == document_id, WorkspaceMember.user_id == user_id)
        )

    def find_by_checksum(self, *, workspace_id: UUID, checksum: str) -> Document | None:
        return self._session.scalar(
            select(Document).where(
                Document.workspace_id == workspace_id, Document.checksum == checksum
            )
        )

    def add_unless_duplicate(self, **values: Any) -> Document | None:
        """Insert, or return None if the workspace already has a file with this checksum.

        The database decides, so two simultaneous uploads cannot both succeed.
        """
        return self._session.scalar(
            pg_insert(Document)
            .values(**values)
            .on_conflict_do_nothing(index_elements=["workspace_id", "checksum"])
            .returning(Document)
        )

    def list_page(
        self,
        *,
        workspace_id: UUID,
        limit: int,
        status: str | None = None,
        after: tuple[datetime, UUID] | None = None,
    ) -> list[Document]:
        """Newest first, starting after the given (created_at, id) position."""
        query = select(Document).where(Document.workspace_id == workspace_id)
        if status is not None:
            query = query.where(Document.status == status)
        if after is not None:
            created_at, document_id = after
            query = query.where(
                or_(
                    Document.created_at < created_at,
                    and_(Document.created_at == created_at, Document.id > document_id),
                )
            )
        return list(
            self._session.scalars(
                query.order_by(Document.created_at.desc(), Document.id).limit(limit)
            )
        )

    def list_pages(self, document_id: UUID, *, from_page: int, limit: int) -> list[DocumentPage]:
        """Call only after get_for_user has allowed access to the document."""
        return list(
            self._session.scalars(
                select(DocumentPage)
                .where(
                    DocumentPage.document_id == document_id, DocumentPage.page_number >= from_page
                )
                .order_by(DocumentPage.page_number)
                .limit(limit)
            )
        )

    def restart(self, document_id: UUID, *, config_hash: str) -> bool:
        """Back to "uploaded" if it failed, or if its pages were made with other settings.

        Of several simultaneous calls only one gets True.
        """
        made_with = (
            select(ProcessingJob.config_hash)
            .where(ProcessingJob.document_id == document_id, ProcessingJob.status == "succeeded")
            .order_by(ProcessingJob.completed_at.desc())
            .limit(1)
            .scalar_subquery()
        )
        updated = self._session.scalar(
            update(Document)
            .where(
                Document.id == document_id,
                or_(
                    Document.status == "failed",
                    and_(Document.status == "ready", made_with != config_hash),
                ),
            )
            .values(status="uploaded")
            .returning(Document.id)
            .execution_options(synchronize_session=False)
        )
        return updated is not None

    # The methods below are for the worker, which acts on a job and not for a user.

    def storage_key(self, document_id: UUID) -> str | None:
        return self._session.scalar(select(Document.storage_key).where(Document.id == document_id))

    def filename(self, document_id: UUID) -> str | None:
        return self._session.scalar(select(Document.filename).where(Document.id == document_id))

    def set_status(self, document_id: UUID, status: str, *, page_count: int | None = None) -> None:
        values: dict[str, Any] = {"status": status}
        if page_count is not None:
            values["page_count"] = page_count
        self._session.execute(update(Document).where(Document.id == document_id).values(**values))

    def replace_pages(self, document_id: UUID, pages: list[dict[str, Any]]) -> None:
        self._session.execute(delete(DocumentPage).where(DocumentPage.document_id == document_id))
        if pages:
            self._session.execute(
                insert(DocumentPage), [{"document_id": document_id, **page} for page in pages]
            )
