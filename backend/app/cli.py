"""Account and dataset commands. Run from backend/: uv run python -m app.cli --help"""

import json
from datetime import timedelta
from pathlib import Path
from typing import Annotated, NoReturn

import typer
from fastapi import FastAPI
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.security import create_access_token
from app.db.models import User, Workspace, WorkspaceMember
from app.db.repositories.users import UserRepository
from app.db.repositories.workspaces import WorkspaceRepository
from app.db.session import get_session_factory
from app.modules.auth.passwords import MAX_LENGTH, MIN_LENGTH, hash_password
from app.modules.auth.service import EMAIL_PATTERN

DEV_EMAIL = "dev@docgauge.local"
DEV_PASSWORD = "docgauge-development"  # noqa: S105 - public, seed-dev refuses production

cli = typer.Typer(no_args_is_help=True)


@cli.callback()
def main() -> None:
    """DocGauge account and dataset commands."""


def _add_dataset_commands() -> None:
    from app.dataset_cli import datasets  # imports the dataset modules only when it is used

    cli.add_typer(datasets, name="dataset")


def add_workspace(session: Session, owner: User, name: str) -> Workspace:
    workspace = Workspace(name=name)
    session.add(workspace)
    session.flush()
    session.add(WorkspaceMember(workspace_id=workspace.id, user_id=owner.id, role="owner"))
    session.flush()
    return workspace


def seed_dev_data(session: Session) -> tuple[User, Workspace]:
    """Create the development user and workspace, or return the existing ones."""
    user = UserRepository(session).find_by_email(DEV_EMAIL)
    if user is None:
        user = User(email=DEV_EMAIL)
        session.add(user)
    if user.password_hash is None:
        user.password_hash = hash_password(DEV_PASSWORD)
    session.flush()

    existing = WorkspaceRepository(session).list_for_user(user.id)
    if existing:
        return user, existing[0][0]

    return user, add_workspace(session, user, "Development")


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
    typer.echo(f"password:  {DEV_PASSWORD} (unless you changed it)")
    typer.echo(f"workspace: {workspace.id}")
    typer.echo(f"token:     {token}")


# Asked for instead of taken as an option, so that it does not end up in the shell history.
Password = Annotated[str, typer.Option(prompt=True, hide_input=True, confirmation_prompt=True)]


def _stop(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(code=1)


def _check_password(password: str) -> None:
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        _stop(f"The password must have {MIN_LENGTH} to {MAX_LENGTH} characters.")


@cli.command()
def export_openapi(target: Path) -> None:
    """Write the API schema, from which the web app generates its types."""
    from app.main import create_app  # only this command needs the whole API

    target.write_text(openapi_text(create_app()), encoding="utf-8", newline="\n")


def openapi_text(app: FastAPI) -> str:
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"


@cli.command()
def create_user(email: str, password: Password) -> None:
    """Create an account with its own workspace."""
    if not EMAIL_PATTERN.fullmatch(email):
        _stop("This is not a supported email address.")
    _check_password(password)
    with get_session_factory().begin() as session:
        if UserRepository(session).find_by_email(email) is not None:
            _stop("An account with this email already exists.")
        user = User(email=email, password_hash=hash_password(password))
        session.add(user)
        session.flush()
        add_workspace(session, user, "Personal")
    typer.echo("Account created.")


@cli.command()
def set_password(email: str, password: Password) -> None:
    """Replace the password of an account. Tokens issued earlier stay valid until they expire."""
    _check_password(password)
    with get_session_factory().begin() as session:
        user = UserRepository(session).find_by_email(email)
        if user is None:
            _stop("There is no account with this email.")
        user.password_hash = hash_password(password)
    typer.echo("Password changed.")


@cli.command()
def ask(
    question: str,
    email: Annotated[str, typer.Option(help="Searches the first workspace of this account.")],
    model: Annotated[
        str, typer.Option(help="Id from DOCGAUGE_LLM_MODELS; the first if empty.")
    ] = "",
) -> None:
    """Answer a question from the documents, with checked sources. Until there is a chat."""
    import asyncio

    from app.db.repositories.documents import DocumentRepository
    from app.modules.answering.service import AnswerService
    from app.modules.documents.config import config_hash
    from app.modules.providers.inference import (
        InferenceClient,
        InferenceEmbedder,
        InferenceReranker,
    )
    from app.modules.providers.llm.config import build_provider
    from app.modules.retrieval.service import RetrievalService

    settings = get_settings()
    configs = [c for c in settings.llm_models if not model or c.id == model]
    if not configs:
        _stop("No such model. Set DOCGAUGE_LLM_MODELS, see .env.example.")
    config = configs[0]
    client = InferenceClient(url=settings.inference_url)
    reranker = (
        InferenceReranker(client, model=settings.reranker_model)
        if settings.reranker_model
        else None
    )
    with get_session_factory()() as session:
        user = UserRepository(session).find_by_email(email)
        workspaces = WorkspaceRepository(session).list_for_user(user.id) if user else []
        if not workspaces:
            _stop("There is no account with this email, or it has no workspace.")
        answers = AnswerService(
            retrieval=RetrievalService(
                session=session,
                embedder=InferenceEmbedder(client, model=settings.embedding_model),
                reranker=reranker,
                config_hash=config_hash(),
            ),
            documents=DocumentRepository(session),
            provider=build_provider(config),
            model=config,
            rerank=reranker is not None,  # on where it is set up (ADR 11)
        )
        sources = answers.find_sources(workspace_id=workspaces[0][0].id, question=question)
    answer = asyncio.run(answers.generate(question, sources))

    seconds = answer.generation.latency_ms / 1000 if answer.generation else 0
    typer.echo(f"{config.label}, prompt {answer.prompt_version}, {seconds:.1f} s\n")
    if not answer.found:
        typer.echo("The documents do not answer this question.")
        return
    typer.echo(answer.text + (" [cut off]" if answer.truncated else ""))
    typer.echo("")
    for citation in answer.citations:
        state = "verified" if citation.verified else f"NOT VERIFIED ({citation.problem})"
        where = (
            f"{citation.source.filename}, page {citation.page}" if citation.source else "unknown"
        )
        typer.echo(f"[{citation.label}] {state}, {where}: {citation.quote or ''}")


_add_dataset_commands()

if __name__ == "__main__":
    cli()
