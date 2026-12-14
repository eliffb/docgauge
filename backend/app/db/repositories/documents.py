from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, WorkspaceMember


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
