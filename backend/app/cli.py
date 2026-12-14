"""Developer commands. Run from backend/: uv run python -m app.cli seed-dev"""

from datetime import timedelta

import typer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.security import create_access_token
from app.db.models import User, Workspace, WorkspaceMember
from app.db.repositories.workspaces import WorkspaceRepository
from app.db.session import get_session_factory

DEV_EMAIL = "dev@docgauge.local"

cli = typer.Typer(no_args_is_help=True)


@cli.callback()
def main() -> None:
    """DocGauge developer commands."""


def seed_dev_data(session: Session) -> tuple[User, Workspace]:
    """Create the development user and workspace, or return the existing ones."""
    user = session.scalar(select(User).where(User.email == DEV_EMAIL))
    if user is None:
        user = User(email=DEV_EMAIL)
        session.add(user)
        session.flush()

    existing = WorkspaceRepository(session).list_for_user(user.id)
    if existing:
        return user, existing[0][0]

    workspace = Workspace(name="Development")
    session.add(workspace)
    session.flush()
    session.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="owner"))
    session.flush()
    return user, workspace


@cli.command()
def seed_dev(days: int = typer.Option(30, min=1, help="Token lifetime in days.")) -> None:
    """Create a development user and workspace, and print an access token."""
    settings = get_settings()
    if settings.environment == "production":
        typer.echo("seed-dev is disabled in production.", err=True)
        raise typer.Exit(code=1)

    with get_session_factory().begin() as session:
        user, workspace = seed_dev_data(session)

    token = create_access_token(
        user.id, secret=settings.jwt_secret.get_secret_value(), ttl=timedelta(days=days)
    )
    typer.echo(f"user:      {user.email}")
    typer.echo(f"workspace: {workspace.id}")
    typer.echo(f"token:     {token}")


if __name__ == "__main__":
    cli()
