"""Account and dataset commands. Run from backend/: uv run python -m app.cli --help"""

import json
from collections import Counter
from collections.abc import Callable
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
from app.modules.documents.config import hash_config, pipeline_config
from app.modules.documents.parsers.base import DocumentParser
from app.modules.evaluation.dataset import (
    Dataset,
    DatasetError,
    Question,
    load_dataset,
    quote_on_page,
)
from app.modules.evaluation.sources import SourceError, download, read_pages

DEV_EMAIL = "dev@docgauge.local"
DEV_PASSWORD = "docgauge-development"  # noqa: S105 - public, seed-dev refuses production

cli = typer.Typer(no_args_is_help=True)


@cli.callback()
def main() -> None:
    """DocGauge account and dataset commands."""


datasets = typer.Typer(no_args_is_help=True, help="Evaluation datasets, see datasets/README.md.")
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


DatasetDir = Annotated[
    Path, typer.Argument(exists=True, file_okay=False, help="For example ../datasets/mini")
]


def _open_dataset(directory: Path) -> tuple[Dataset, Path]:
    try:
        dataset = load_dataset(directory)
    except DatasetError as exc:
        _stop(f"The dataset is not valid: {exc}")
    # Next to the datasets and ignored by git, so that PDFs are never committed.
    return dataset, directory.resolve().parent / ".cache" / dataset.name


def _download_all(dataset: Dataset, cache: Path) -> None:
    for document in dataset.documents:
        try:
            download(document, cache)
        except SourceError as exc:
            _stop(str(exc))
        typer.echo(f"ok  {document.id}")


def _parser() -> tuple[DocumentParser, str]:
    """The parser of the worker, and a key that changes whenever its output may change."""
    from app.modules.documents.parsers.docling import DoclingParser
    from app.modules.documents.parsers.ocr import TesseractOcr
    from app.modules.documents.parsers.pdfium import PdfiumParser

    settings = get_settings()
    parser_class = DoclingParser if settings.parser == "docling" else PdfiumParser
    config = pipeline_config()
    key = hash_config({"parser": config["parser"], "ocr": config["ocr"]})
    return parser_class(max_pages=settings.max_pdf_pages, ocr=TesseractOcr()), key


def _all_pages(dataset: Dataset, cache: Path) -> dict[str, list[str]]:
    parser, key = _parser()
    pages = {}
    for document in dataset.documents:
        typer.echo(f"reading {document.id} ({document.pages} pages)")
        pages[document.id] = read_pages(document, cache, parser, key)
        found = len(pages[document.id])
        if found != document.pages:
            _stop(f"{document.id}: expected {document.pages} pages, found {found}")
    return pages


@datasets.command("download")
def dataset_download(directory: DatasetDir) -> None:
    """Download the PDFs of a dataset and compare them with their checksums."""
    dataset, cache = _open_dataset(directory)
    _download_all(dataset, cache)


@datasets.command("pages")
def dataset_pages(directory: DatasetDir) -> None:
    """Write the text of every page to a file, to write and review questions against."""
    dataset, cache = _open_dataset(directory)
    _download_all(dataset, cache)
    for document_id, texts in _all_pages(dataset, cache).items():
        target = cache / "pages" / document_id
        target.mkdir(parents=True, exist_ok=True)
        for number, text in enumerate(texts, start=1):
            (target / f"page-{number:03}.txt").write_text(text, encoding="utf-8")
    typer.echo(f"Pages are in {cache / 'pages'}")


@datasets.command("check")
def dataset_check(directory: DatasetDir) -> None:
    """Check that every quote is on its page, as the worker reads that page."""
    dataset, cache = _open_dataset(directory)
    _download_all(dataset, cache)
    pages = _all_pages(dataset, cache)
    problems = [
        f"{question.id}: not on page {evidence.page} of {evidence.document}: {evidence.quote!r}"
        for question in dataset.questions
        for evidence in question.evidence
        if not quote_on_page(evidence.quote, pages[evidence.document][evidence.page - 1])
    ]
    for problem in problems:
        typer.echo(problem, err=True)

    def count(key: Callable[[Question], str]) -> str:
        counts = Counter(map(key, dataset.questions))
        return ", ".join(f"{name} {number}" for name, number in sorted(counts.items()))

    typer.echo(f"{dataset.name} v{dataset.version}: {len(dataset.questions)} questions")
    typer.echo(f"  types:     {count(lambda question: question.type)}")
    typer.echo(f"  languages: {count(lambda question: question.language)}")
    typer.echo(f"  status:    {count(lambda question: question.status)}")
    if problems:
        _stop(f"{len(problems)} quotes were not found.")
    typer.echo("All quotes were found on their pages.")


if __name__ == "__main__":
    cli()
