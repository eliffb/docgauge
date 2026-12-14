from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import CurrentUser, DbSession
from app.config import get_settings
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
    # So that a client can refuse a large file before sending it.
    max_upload_bytes: int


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
        max_upload_bytes=get_settings().max_upload_bytes,
    )
