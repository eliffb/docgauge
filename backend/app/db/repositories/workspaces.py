from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Workspace, WorkspaceMember


class WorkspaceRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_membership(self, *, workspace_id: UUID, user_id: UUID) -> WorkspaceMember | None:
        return self._session.get(WorkspaceMember, (workspace_id, user_id))

    def list_for_user(self, user_id: UUID) -> list[tuple[Workspace, str]]:
        """The user's workspaces with their role in each."""
        rows = self._session.execute(
            select(Workspace, WorkspaceMember.role)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(WorkspaceMember.user_id == user_id)
            .order_by(Workspace.created_at, Workspace.id)
        )
        return [(workspace, role) for workspace, role in rows]
