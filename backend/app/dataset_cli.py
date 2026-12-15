"""Evaluation datasets. See datasets/README.md."""

import hashlib
import json
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, NoReturn
from uuid import UUID

import httpx2
import typer
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.text import quote_in_text
from app.db.models import Document, User
from app.db.repositories.search import SearchRepository, SearchScope
from app.db.repositories.users import UserRepository
from app.db.repositories.workspaces import WorkspaceRepository
from app.db.session import get_session_factory
from app.modules.documents.config import config_hash, hash_config, pipeline_config
from app.modules.documents.parsers.base import DocumentParser
from app.modules.documents.service import DocumentService
from app.modules.evaluation.dataset import (
    QUESTIONS_FILE,
    Dataset,
    DatasetError,
    Question,
    load_dataset,
)
from app.modules.evaluation.retrieval import VARIANTS, as_json, markdown, run
from app.modules.evaluation.sources import SourceError, download, pdf_path, read_pages
from app.modules.providers.inference import InferenceClient, InferenceEmbedder, InferenceReranker
from app.modules.retrieval.service import RetrievalService
from app.storage import get_storage

datasets = typer.Typer(no_args_is_help=True, help="Evaluation datasets, see datasets/README.md.")


def _stop(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(code=1)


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
        if not quote_in_text(evidence.quote, pages[evidence.document][evidence.page - 1])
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


def _evaluation_workspace(session: Session, owner: User, dataset: Dataset) -> UUID:
    """Its own workspace, so that the scores do not depend on other documents of the owner."""
    from app.cli import add_workspace

    name = f"Evaluation: {dataset.name} v{dataset.version}"
    for workspace, _ in WorkspaceRepository(session).list_for_user(owner.id):
        if workspace.name == name:
            return workspace.id
    workspace_id = add_workspace(session, owner, name).id
    session.commit()
    return workspace_id


def _upload_all(
    service: DocumentService, workspace_id: UUID, dataset: Dataset, cache: Path
) -> dict[str, UUID]:
    """Uploading the same file again returns the document that is already there."""
    documents = {}
    for document in dataset.documents:
        with pdf_path(cache, document).open("rb") as file:
            result = service.upload(
                workspace_id=workspace_id, filename=f"{document.id}.pdf", source=file
            )
        documents[document.id] = result.document.id
    return documents


def _wait_until_searchable(
    session: Session,
    service: DocumentService,
    *,
    owner: User,
    workspace_id: UUID,
    documents: dict[str, UUID],
    timeout_minutes: int,
) -> None:
    """Until every document has an index for the current settings. Older ones are redone."""
    search = SearchRepository(session)
    deadline = time.monotonic() + timeout_minutes * 60
    restarted: set[UUID] = set()
    last_report = 0.0
    while True:
        session.expire_all()  # see what the worker has written meanwhile
        waiting = []
        for dataset_id, document_id in documents.items():
            scope = SearchScope(workspace_id, config_hash(), [document_id])
            if search.count_not_searchable(scope) == 0:
                continue
            document = session.get(Document, document_id)
            assert document is not None  # noqa: S101 - uploaded a moment ago
            if document.status == "failed":
                _stop(f"{dataset_id} could not be processed. See it in the web app.")
            if document.status == "ready" and document_id not in restarted:
                # Processed with other settings, for example another embedding model.
                service.reprocess(document_id=document_id, user_id=owner.id)
                restarted.add(document_id)
            waiting.append(dataset_id)
        if not waiting:
            return
        if time.monotonic() > deadline:
            _stop(f"Not processed after {timeout_minutes} minutes: {', '.join(waiting)}")
        if time.monotonic() - last_report > 30:
            typer.echo(f"waiting for {', '.join(waiting)}")
            last_report = time.monotonic()
        time.sleep(3)


def _inference_health() -> dict[str, Any]:
    try:
        health: dict[str, Any] = httpx2.get(
            f"{get_settings().inference_url}/health", timeout=5
        ).json()
    except (httpx2.HTTPError, ValueError):
        return {}
    return health


def _report_name(dataset: Dataset, created: datetime) -> str:
    model = get_settings().embedding_model.split("@")[0].split("/")[-1].lower()
    return f"{dataset.name}-v{dataset.version}-{model}-{created:%Y%m%d-%H%M%S}"


@datasets.command("evaluate")
def dataset_evaluate(
    directory: DatasetDir,
    owner: Annotated[
        str, typer.Option(help="Email of the account that gets the evaluation workspace.")
    ],
    out: Annotated[
        Path | None,
        typer.Option(help="Folder for the report. Default: experiments/results of the repository."),
    ] = None,
    timeout_minutes: Annotated[int, typer.Option(min=1)] = 60,
    git_sha: Annotated[str, typer.Option(envvar="GIT_SHA", help="Commit of the code.")] = "",
) -> None:
    """Process the documents and measure every search setting with the dataset's questions."""
    # Here, not at the top: the queue client reads the settings as soon as it is imported, and
    # importing app.cli must work without them (the e2e tests take DEV_PASSWORD from it).
    from app.workers.dispatch import dispatch_job

    dataset, cache = _open_dataset(directory)
    _download_all(dataset, cache)
    settings = get_settings()
    out = out or directory.resolve().parents[1] / "experiments" / "results"
    with get_session_factory()() as session:
        user = UserRepository(session).find_by_email(owner)
        if user is None:
            _stop(f"There is no account {owner}.")
        documents_service = DocumentService(
            session=session,
            storage=get_storage(),
            dispatch=dispatch_job,
            max_upload_bytes=settings.max_upload_bytes,
        )
        workspace_id = _evaluation_workspace(session, user, dataset)
        documents = _upload_all(documents_service, workspace_id, dataset, cache)
        _wait_until_searchable(
            session,
            documents_service,
            owner=user,
            workspace_id=workspace_id,
            documents=documents,
            timeout_minutes=timeout_minutes,
        )
        typer.echo("All documents are processed. Searching…")
        client = InferenceClient(url=settings.inference_url)
        reranker = (
            InferenceReranker(client, model=settings.reranker_model)
            if settings.reranker_model
            else None
        )
        service = RetrievalService(
            session=session,
            embedder=InferenceEmbedder(client, model=settings.embedding_model),
            reranker=reranker,
            config_hash=config_hash(),
        )
        variants = [variant for variant in VARIANTS if reranker or not variant.rerank]
        report = run(
            service,
            workspace_id=workspace_id,
            dataset=dataset,
            documents=documents,
            variants=variants,
        )

    created = datetime.now(UTC)
    pipeline = pipeline_config()
    inference = _inference_health()
    table = markdown(dataset, report)
    questions_file = directory / QUESTIONS_FILE
    details = {
        "dataset": {
            "name": dataset.name,
            "version": dataset.version,
            "questions_sha256": hashlib.sha256(questions_file.read_bytes()).hexdigest(),
        },
        "created_at": created.isoformat(timespec="seconds"),
        "git_sha": git_sha or None,
        "config_hash": config_hash(),
        "pipeline": pipeline,
        "reranker_model": settings.reranker_model or None,
        "inference": inference,
        "variants": as_json(report),
    }
    out.mkdir(parents=True, exist_ok=True)
    name = _report_name(dataset, created)
    header = (
        f"# {dataset.name} v{dataset.version}: retrieval\n\n"
        f"- Date: {created:%Y-%m-%d %H:%M} UTC, commit {git_sha or 'unknown'}\n"
        f"- Embedding model: `{settings.embedding_model}`\n"
        f"- Reranker: `{settings.reranker_model or 'none'}`\n"
        f"- Parser: {pipeline['parser']['name']}, "
        f"device: {inference.get('device', 'unknown')}\n\n"
    )
    (out / f"{name}.md").write_text(header + table, encoding="utf-8", newline="\n")
    (out / f"{name}.json").write_text(
        json.dumps(details, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    typer.echo("")
    typer.echo(table)
    typer.echo(f"Written to {out / name}.md and .json")
