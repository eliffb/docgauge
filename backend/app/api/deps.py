from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.security import InvalidTokenError, decode_access_token
from app.db.models import User, WorkspaceMember
from app.db.repositories.workspaces import WorkspaceRepository
from app.db.session import get_db

# "function" closes the session before the response is sent. Otherwise a slow file download
# would keep a database connection busy until its last byte.
DbSession = Annotated[Session, Depends(get_db, scope="function")]
_bearer = HTTPBearer(auto_error=False, description="Access token (JWT)")


def get_current_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    # One answer for every failure, so a caller cannot learn which check failed.
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Invalid or missing access token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized
    try:
        user_id = decode_access_token(
            credentials.credentials, secret=get_settings().jwt_secret.get_secret_value()
        )
    except InvalidTokenError:
        raise unauthorized from None

    user = db.get(User, user_id)
    if user is None:
        raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_workspace_member(
    workspace_id: UUID, db: DbSession, user: CurrentUser
) -> WorkspaceMember:
    """For routes under /workspaces/{workspace_id}."""
    membership = WorkspaceRepository(db).get_membership(workspace_id=workspace_id, user_id=user.id)
    if membership is None:
        # 404, not 403: a 403 would confirm that the workspace exists.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Workspace not found")
    return membership


CurrentMembership = Annotated[WorkspaceMember, Depends(require_workspace_member)]
