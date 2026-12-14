from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import CurrentUser, DbSession
from app.db.repositories.workspaces import WorkspaceRepository

router = APIRouter(tags=["auth"])


class WorkspaceSummary(BaseModel):
    id: UUID
    name: str
    role: str


class MeResponse(BaseModel):
    id: UUID
    email: str
    workspaces: list[WorkspaceSummary]


@router.get("/me")
def me(user: CurrentUser, db: DbSession) -> MeResponse:
    """The signed-in user and the workspaces they belong to."""
    workspaces = WorkspaceRepository(db).list_for_user(user.id)
    return MeResponse(
        id=user.id,
        email=user.email,
        workspaces=[
            WorkspaceSummary(id=workspace.id, name=workspace.name, role=role)
            for workspace, role in workspaces
        ],
    )
