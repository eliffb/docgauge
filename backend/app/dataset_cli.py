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


def _results_folder(directory: Path) -> Path:
    return directory.resolve().parents[1] / "experiments" / "results"


def _prepare(
    session: Session, dataset: Dataset, cache: Path, owner: str, timeout_minutes: int
) -> tuple[UUID, dict[str, UUID]]:
    """The evaluation workspace with every document of the dataset searchable."""
    # Here, not at the top: the queue client reads the settings as soon as it is imported, and
    # importing app.cli must work without them (the e2e tests take DEV_PASSWORD from it).
    from app.workers.dispatch import dispatch_job

    user = UserRepository(session).find_by_email(owner)
    if user is None:
        _stop(f"There is no account {owner}.")
    service = DocumentService(
        session=session,
        storage=get_storage(),
        dispatch=dispatch_job,
        max_upload_bytes=get_settings().max_upload_bytes,
    )
    workspace_id = _evaluation_workspace(session, user, dataset)
    documents = _upload_all(service, workspace_id, dataset, cache)
    _wait_until_searchable(
        session,
        service,
        owner=user,
        workspace_id=workspace_id,
        documents=documents,
        timeout_minutes=timeout_minutes,
    )
    return workspace_id, documents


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
    dataset, cache = _open_dataset(directory)
    _download_all(dataset, cache)
    settings = get_settings()
    out = out or _results_folder(directory)
    with get_session_factory()() as session:
        workspace_id, documents = _prepare(session, dataset, cache, owner, timeout_minutes)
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


def _answers_table(dataset: Dataset) -> str:
    # One table per dataset version: a new version may score differently.
    return f"answers-{dataset.name}-v{dataset.version}.md"


def _model_setup(
    model: str, prompt: str, *, pages: bool, rerank: bool, context: str = "retrieval"
) -> tuple[Any, Any, Any]:
    """The model's configuration, its provider and the prompt, after checking they can run."""
    import asyncio

    from app.modules.answering.prompts import CURRENT, load_prompt
    from app.modules.answering.service import PAGES_PROMPT
    from app.modules.evaluation.experiment import CLOSED_BOOK_PROMPT
    from app.modules.providers.llm.config import MissingApiKeyError, build_provider

    settings = get_settings()
    config = next((c for c in settings.llm_models if c.id == model), None)
    if config is None:
        _stop(f"No model {model!r}. Set DOCGAUGE_LLM_MODELS, see .env.example.")
    try:
        provider = build_provider(config)
        chosen_prompt = load_prompt(
            prompt
            or (CLOSED_BOOK_PROMPT if context == "closed_book" else None)
            or (PAGES_PROMPT if pages else CURRENT)
        )
    except (MissingApiKeyError, FileNotFoundError) as exc:
        _stop(str(exc))
    if not asyncio.run(provider.health_check()):
        _stop(f"{config.label} does not answer. Is the model server running and the model there?")
    if pages and not config.vision:
        _stop(f'{config.label} cannot read images; set "vision": true only if it can.')
    if rerank and not settings.reranker_model:
        _stop("No reranker is set up; use --no-rerank.")
    return config, provider, chosen_prompt


def _answer_service(
    session: Session,
    config: Any,
    provider: Any,
    prompt: Any,
    *,
    sources: int,
    rerank: bool,
    pages: bool,
) -> Any:
    from app.db.repositories.documents import DocumentRepository
    from app.modules.answering.pages import PageImages
    from app.modules.answering.service import AnswerService

    settings = get_settings()
    client = InferenceClient(url=settings.inference_url)
    repository = DocumentRepository(session)
    return AnswerService(
        retrieval=RetrievalService(
            session=session,
            embedder=InferenceEmbedder(client, model=settings.embedding_model),
            reranker=(InferenceReranker(client, model=settings.reranker_model) if rerank else None),
            config_hash=config_hash(),
        ),
        documents=repository,
        provider=provider,
        model=config,
        prompt=prompt,
        pages=PageImages(storage=get_storage(), documents=repository) if pages else None,
        sources=sources,
        rerank=rerank,
    )


@datasets.command("answer")
def dataset_answer(
    directory: DatasetDir,
    owner: Annotated[
        str, typer.Option(help="Email of the account that gets the evaluation workspace.")
    ],
    model: Annotated[str, typer.Option(help="Id from DOCGAUGE_LLM_MODELS.")],
    prompt: Annotated[str, typer.Option(help="Prompt version, for example answer-v2.")] = "",
    sources: Annotated[int, typer.Option(min=1, max=20, help="Sources given to the model.")] = 5,
    rerank: Annotated[bool, typer.Option(help="Rerank the search results.")] = True,
    repair: Annotated[
        bool, typer.Option(help="Ask once more when a quote is not found in its source.")
    ] = False,
    pages: Annotated[
        bool, typer.Option(help="Also give the model images of the pages (multimodal mode).")
    ] = False,
    limit: Annotated[
        int | None, typer.Option(min=1, help="Only the first questions, to try a setting.")
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option(help="Folder for the report. Default: experiments/results of the repository."),
    ] = None,
    timeout_minutes: Annotated[int, typer.Option(min=1)] = 60,
    git_sha: Annotated[str, typer.Option(envvar="GIT_SHA", help="Commit of the code.")] = "",
) -> None:
    """Answer every question with one model and prompt, and measure search and answers apart."""
    from app.modules.evaluation import answers

    dataset, cache = _open_dataset(directory)
    _download_all(dataset, cache)
    settings = get_settings()
    config, provider, chosen_prompt = _model_setup(model, prompt, pages=pages, rerank=rerank)
    out = out or _results_folder(directory)
    run_settings = answers.Settings(
        model_id=config.id,
        model_label=config.label,
        prompt=chosen_prompt.version,
        sources=sources,
        rerank=rerank,
        repair=repair,
    )

    with get_session_factory()() as session:
        workspace_id, documents = _prepare(session, dataset, cache, owner, timeout_minutes)
        service = _answer_service(
            session, config, provider, chosen_prompt, sources=sources, rerank=rerank, pages=pages
        )

        def progress(number: int, total: int, result: answers.AnswerResult) -> None:
            state = "answered" if result.answer.found else "not found"
            typer.echo(f"{number}/{total} {result.question.id}: {state}, {result.seconds:.1f} s")

        typer.echo(f"Answering with {config.label}, prompt {chosen_prompt.version}…")
        results = answers.run(
            service,
            workspace_id=workspace_id,
            dataset=dataset,
            documents=documents,
            repair=repair,
            limit=limit,
            on_question=progress,
        )

    scorer = answers.Scorer(documents)
    created = datetime.now(UTC)
    name = (
        f"{dataset.name}-v{dataset.version}-answers-{config.id}-{chosen_prompt.version}"
        f"-s{sources}{'' if rerank else '-norerank'}{'-repair' if repair else ''}"
        f"{'-pages' if pages else ''}"
        f"-{created:%Y%m%d-%H%M%S}"
    )
    header = (
        f"# {dataset.name} v{dataset.version}: answers\n\n"
        f"- Date: {created:%Y-%m-%d %H:%M} UTC, commit {git_sha or 'unknown'}\n"
        f"- Model: {config.label} (`{config.model}`), prompt `{chosen_prompt.version}`\n"
        f"- Questions: {len(results)}"
        f"{f' (the first {limit})' if limit else ''}\n\n"
    )
    details = {
        "dataset": {
            "name": dataset.name,
            "version": dataset.version,
            "questions_sha256": hashlib.sha256(
                (directory / QUESTIONS_FILE).read_bytes()
            ).hexdigest(),
        },
        "created_at": created.isoformat(timespec="seconds"),
        "git_sha": git_sha or None,
        "config_hash": config_hash(),
        "settings": run_settings.__dict__,
        "model": {"model": config.model, "context_tokens": config.context_tokens},
        "prompt_sha256": chosen_prompt.sha256,
        "embedding_model": settings.embedding_model,
        "reranker_model": settings.reranker_model if rerank else None,
        "limit": limit,
    } | answers.as_json(results, scorer)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.md").write_text(
        header + answers.markdown(run_settings, results, scorer), encoding="utf-8", newline="\n"
    )
    (out / f"{name}.json").write_text(
        json.dumps(details, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    row = answers.table_row(run_settings, answers.summarize(results, scorer))
    if not limit:  # a partial run is not comparable with full ones
        _add_row(out / _answers_table(dataset), dataset, row, name)
    typer.echo("")
    typer.echo(answers.TABLE_HEADER)
    typer.echo(row)
    typer.echo(f"Written to {out / name}.md and .json")


def _add_row(table: Path, dataset: Dataset, row: str, report: str) -> None:
    """One table with every full run, so that settings are compared on the same questions."""
    if not table.exists():
        table.write_text(
            f"# {dataset.name} v{dataset.version}: answers of every setting\n\n"
            f"{_answers_explanation()}\n"
            f"{_header_with_report()}\n",
            encoding="utf-8",
            newline="\n",
        )
    with table.open("a", encoding="utf-8", newline="\n") as file:
        file.write(f"{row} [report]({report}.md) |\n")


def _answers_explanation() -> str:
    from app.modules.evaluation.answers import EXPLANATION

    return EXPLANATION


def _header_with_report() -> str:
    from app.modules.evaluation.answers import TABLE_HEADER

    first, second = TABLE_HEADER.split("\n")
    return f"{first} Report |\n{second}---|"


ReportFile = Annotated[
    Path,
    typer.Argument(
        exists=True,
        dir_okay=False,
        help="A .json report of dataset answer, or a .jsonl run of dataset experiment.",
    ),
]


def _scored(path: Path, dataset: Dataset) -> list[Any]:
    from app.modules.evaluation.reports import ReportError, score_report

    try:
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".jsonl":  # a run of an experiment: one answer per line
            report: Any = {"questions": [json.loads(line) for line in text.splitlines() if line]}
        else:
            report = json.loads(text)
        return score_report(report, dataset)
    except (ValueError, KeyError, ReportError) as exc:
        _stop(f"{path.name} cannot be scored: {exc}")


def _share_text(share: Any) -> str:
    if share is None:
        return "-"
    return (
        f"{share.value * 100:.0f}% ({share.low * 100:.0f}-{share.high * 100:.0f}), "
        f"{share.questions} questions"
    )


@datasets.command("score")
def dataset_score(directory: DatasetDir, report: ReportFile) -> None:
    """Score a saved report again with the dataset's answer keys, without asking the model."""
    from app.modules.evaluation.reports import METRICS, share, values

    dataset, _ = _open_dataset(directory)
    scored = _scored(report, dataset)
    for item in scored:
        if item.correct is False:
            reason = "no answer" if not item.text else "without " + ", ".join(item.missing_keys)
            typer.echo(f"{item.question_id}: {reason}")
    for metric in METRICS:
        typer.echo(f"{metric:<10} {_share_text(share(values(scored, metric)))}")


@datasets.command("compare")
def dataset_compare(directory: DatasetDir, first: ReportFile, second: ReportFile) -> None:
    """Compare two reports on the same questions: is the difference more than chance?"""
    from app.modules.evaluation.reports import METRICS, compare

    dataset, _ = _open_dataset(directory)
    a, b = _scored(first, dataset), _scored(second, dataset)
    typer.echo(f"first:  {first.name}\nsecond: {second.name}")
    for metric in METRICS:
        result = compare(a, b, metric)
        if result is None:
            continue
        d = result.difference
        verdict = (
            ("second is better" if d.mean > 0 else "first is better")
            if d.decided
            else "not decided: the interval contains zero"
        )
        typer.echo(
            f"{metric:<10} {result.first.value * 100:3.0f}% -> {result.second.value * 100:3.0f}%"
            f"  difference {d.mean * 100:+.0f} points ({d.low * 100:+.0f} to {d.high * 100:+.0f})"
            f", better on {d.better}, worse on {d.worse} of {d.questions}: {verdict}"
        )


@datasets.command("attribute")
def dataset_attribute(
    directory: DatasetDir,
    normal: ReportFile,
    oracle: ReportFile,
    closed_book: Annotated[
        Path | None,
        typer.Option(exists=True, dir_okay=False, help="A closed-book run of the same model."),
    ] = None,
) -> None:
    """Is a wrong answer the search's fault or the model's? Compares a run with its oracle."""
    from app.modules.evaluation.reports import CAUSES, attribute, share

    dataset, _ = _open_dataset(directory)
    items = attribute(
        _scored(normal, dataset),
        _scored(oracle, dataset),
        _scored(closed_book, dataset) if closed_book else None,
    )
    if not items:
        _stop("The two runs have no questions with answer keys in common.")
    typer.echo(f"{len(items)} questions with answer keys in both runs")
    for cause, text in CAUSES.items():
        ids = [item.question_id for item in items if item.cause == cause]
        typer.echo(f"{len(ids):>3} {len(ids) / len(items) * 100:3.0f}%  {text}")
        if cause != "right" and ids:
            typer.echo(f"      {', '.join(ids)}")
    if closed_book:
        known = {item.question_id: bool(item.by_heart) for item in items}
        typer.echo(f"closed book: right without documents {_share_text(share(known))}")
        right_by_heart = [i.question_id for i in items if i.by_heart and i.cause == "right"]
        if right_by_heart:
            typer.echo(f"      right with the search and by heart: {', '.join(right_by_heart)}")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]
    except (OSError, ValueError) as exc:
        _stop(f"{path.name}: {exc}")


@datasets.command("judge")
def dataset_judge(
    directory: DatasetDir,
    answers_file: Annotated[
        Path,
        typer.Argument(
            exists=True, dir_okay=False, help="A run (.jsonl) or a sheet from dataset labels."
        ),
    ],
    model: Annotated[str, typer.Option(help="Id from DOCGAUGE_LLM_MODELS; best another family.")],
    prompt: Annotated[str, typer.Option(help="Prompt version of the judge.")] = "judge-v1",
    language: Annotated[
        bool, typer.Option(help="A right answer in another language than the question is partial.")
    ] = True,
) -> None:
    """Let a model grade each answer against the reference answer. Continues where it stopped."""
    import asyncio

    from app.modules.evaluation.answers import check_answer
    from app.modules.evaluation.experiment import ExperimentError, RunStore, model_digest
    from app.modules.evaluation.judge import judge, judged_record, language_rule
    from app.modules.evaluation.stats import agreement

    dataset, _ = _open_dataset(directory)
    questions = {question.id: question for question in dataset.questions}
    config, provider, chosen = _model_setup(model, prompt, pages=False, rerank=False)
    records = [r for r in _read_jsonl(answers_file) if r.get("question_id", r["id"]) in questions]
    records = [r for r in records if questions[r.get("question_id", r["id"])].answer is not None]
    served = {r.get("served_model") for r in records} - {None}
    if config.model in served:
        typer.echo(f"Warning: {config.model} grades its own answers; it may favour them.")
    # One file per prompt and judge: judge-v1 and judge-v2 verdicts are compared, not mixed.
    rule = "-lang" if language else ""
    store = RunStore(answers_file.parent, f"{answers_file.stem}.{prompt}{rule}-{config.id}")
    try:
        store.start(
            {
                "dataset": {"name": dataset.name, "version": dataset.version},
                "settings": {
                    "judge": config.id,
                    "prompt": prompt,
                    "language_rule": language,
                    "answers": answers_file.name,
                },
                "model": {"model": config.model, "digest": model_digest(config)},
                "prompt_sha256": chosen.sha256,
            },
            None,
        )
    except ExperimentError as exc:
        _stop(str(exc))
    store.drop_errors()  # answers without a verdict are asked again
    done = store.done()
    todo = [r for r in records if r["id"] not in done]
    typer.echo(f"{len(records) - len(todo)} judged, {len(todo)} to go")
    for number, record in enumerate(todo, start=1):
        question = questions[record.get("question_id", record["id"])]
        started = time.perf_counter()
        try:
            judgement = asyncio.run(
                judge(
                    provider,
                    config,
                    chosen,
                    question,
                    found=bool(record.get("found")) and not record.get("error"),
                    text=record.get("text") or "",
                )
            )
            if language:
                judgement = language_rule(judgement, question, record.get("text") or "")
            line = judged_record(
                record, judgement, seconds=time.perf_counter() - started, error=None
            )
        except Exception as exc:  # JudgeError and model errors: kept, asked again later
            line = judged_record(
                record, None, seconds=time.perf_counter() - started, error=f"{exc}"
            )
        store.add(line)
        typer.echo(f"  {number}/{len(todo)} {record['id']}: {line['verdict'] or line['error']}")

    judged = [j for j in store.records() if j["verdict"]]
    failed = len(store.records()) - len(judged)
    typer.echo("")
    if failed:
        typer.echo(f"{failed} answers have no verdict; run the command again to ask once more.")
    counts = Counter(j["verdict"] for j in judged)
    typer.echo(
        "judge: " + ", ".join(f"{v} {counts[v]}" for v in ("correct", "partial", "incorrect"))
    )
    by_id = {r["id"]: r for r in records}
    pairs = []
    for line in judged:
        answer = by_id.get(line["id"])
        if answer is None:
            continue
        question = questions[line["question_id"]]
        key_right, _ = check_answer(
            question,
            bool(answer.get("found")) and not answer.get("error"),
            answer.get("text") or "",
        )
        if key_right is not None:
            pairs.append(
                (
                    "right" if key_right else "wrong",
                    "right" if line["verdict"] == "correct" else "wrong",
                )
            )
    if pairs:
        result = agreement([a for a, _ in pairs], [b for _, b in pairs])
        typer.echo(
            f"judge and answer keys agree on {result.observed * 100:.0f}% of {result.items} "
            f"answers, kappa {result.kappa:.2f} ({result.low:.2f} to {result.high:.2f})"
        )
        both = Counter(pairs)
        typer.echo(
            f"  keys right, judge not: {both[('right', 'wrong')]}; "
            f"keys wrong, judge right: {both[('wrong', 'right')]}"
        )
    typer.echo(f"Written to {store.answers}")


@datasets.command("labels")
def dataset_labels(
    directory: DatasetDir,
    runs: Annotated[list[Path], typer.Argument(exists=True, dir_okay=False, help="Run files.")],
    out: Annotated[Path, typer.Option(help="The sheet to write, for example labels.jsonl.")],
    count: Annotated[int, typer.Option(min=1)] = 50,
    seed: Annotated[int, typer.Option(help="The same seed draws the same answers.")] = 0,
) -> None:
    """Draw answers for a person to grade, the ground truth that the judge is measured against.

    Each line gets an empty "human" field: write correct, partial or incorrect into it, by the
    same rules as the judge (prompts/judge-v1.txt; judge-v2 for the language rule), without
    looking at the judge's verdicts.
    """
    import random

    if out.exists():
        _stop(f"{out} exists. Labels are work: choose another name instead of overwriting it.")
    dataset, _ = _open_dataset(directory)
    questions = {question.id: question for question in dataset.questions}
    pool = []
    for run_file in runs:
        for record in _read_jsonl(run_file):
            question = questions.get(record["id"])
            if question is None or question.answer is None or record.get("error"):
                continue
            pool.append((run_file.stem, record, question))
    if len(pool) < count:
        _stop(f"Only {len(pool)} answers to draw from; give more runs or a smaller --count.")
    rng = random.Random(seed)  # noqa: S311 - a fixed seed, so that the sheet can be drawn again
    drawn = rng.sample(pool, count)
    with out.open("w", encoding="utf-8", newline="\n") as file:
        for run_name, record, question in drawn:
            line = {
                "id": f"{run_name}/{question.id}",
                "question_id": question.id,
                "question": question.question,
                "reference": question.answer,
                "found": record["found"],
                "text": record.get("text") or "",
                "human": "",
            }
            file.write(json.dumps(line, ensure_ascii=False) + "\n")
    typer.echo(f'{count} answers written to {out}. Fill in every "human" field.')


@datasets.command("calibrate")
def dataset_calibrate(
    sheet: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Labelled sheet.")],
    judged: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="dataset judge of the same sheet.")
    ],
) -> None:
    """How far the judge agrees with the person: Cohen's kappa, and where they differ."""
    from app.modules.evaluation.judge import VERDICTS
    from app.modules.evaluation.stats import agreement

    labels = {line["id"]: line for line in _read_jsonl(sheet)}
    missing = [i for i, line in labels.items() if line.get("human") not in VERDICTS]
    if missing:
        _stop(
            f"{len(missing)} lines have no human label (correct, partial or incorrect): "
            + ", ".join(missing[:5])
        )
    verdicts = {line["id"]: line["verdict"] for line in _read_jsonl(judged) if line["verdict"]}
    common = [i for i in labels if i in verdicts]
    if len(common) < len(labels):
        typer.echo(f"Warning: the judge has no verdict for {len(labels) - len(common)} lines.")
    if not common:
        _stop("The two files have no line in common.")
    human = [labels[i]["human"] for i in common]
    machine = [verdicts[i] for i in common]
    three = agreement(human, machine)
    binary = agreement(
        ["right" if v == "correct" else "wrong" for v in human],
        ["right" if v == "correct" else "wrong" for v in machine],
    )
    typer.echo(f"{three.items} answers labelled by both")
    for name, result in [("three verdicts", three), ("right or not", binary)]:
        typer.echo(
            f"{name:<15} agree on {result.observed * 100:.0f}%, "
            f"kappa {result.kappa:.2f} ({result.low:.2f} to {result.high:.2f})"
        )
    typer.echo("\nperson \\ judge  " + "  ".join(f"{v:>9}" for v in VERDICTS))
    pairs = Counter(zip(human, machine, strict=True))
    for row in VERDICTS:
        typer.echo(f"{row:<15} " + "  ".join(f"{pairs[(row, col)]:>9}" for col in VERDICTS))
    differ = [i for i in common if labels[i]["human"] != verdicts[i]]
    if differ:
        typer.echo("\ndiffer: " + ", ".join(differ))
    # Landis and Koch: above 0.6 is substantial agreement. Below it the judge is not the main
    # metric (IMPLEMENTATION_PLAN, validity rule 1).
    usable = binary.low > 0.6 if three.items >= 30 else False
    typer.echo(
        "\nThe judge can be a main metric: the whole interval of kappa is above 0.6."
        if usable
        else "\nThe judge is not a main metric: kappa is not surely above 0.6 "
        "(or fewer than 30 answers)."
    )


STOP_AFTER_ERRORS = 3  # in a row: the model server is down, the rest would fail too


@datasets.command("experiment")
def dataset_experiment(
    file: Annotated[
        Path,
        typer.Argument(
            exists=True, dir_okay=False, help="For example ../experiments/configs/prompts.yaml"
        ),
    ],
    owner: Annotated[
        str, typer.Option(help="Email of the account that gets the evaluation workspace.")
    ],
    retry_errors: Annotated[
        bool, typer.Option(help="Ask again the questions that ended in an error.")
    ] = False,
    out: Annotated[
        Path | None,
        typer.Option(help="Folder for the runs. Default: experiments/runs of the repository."),
    ] = None,
    timeout_minutes: Annotated[int, typer.Option(min=1)] = 60,
    git_sha: Annotated[str, typer.Option(envvar="GIT_SHA", help="Commit of the code.")] = "",
) -> None:
    """Run every setting of an experiment file; a stopped experiment continues where it was."""
    import asyncio

    from app.modules.evaluation import answers
    from app.modules.evaluation.experiment import (
        ExperimentError,
        RunStore,
        error_record,
        load_experiment,
        model_digest,
        summary,
        summary_row,
    )

    try:
        experiment = load_experiment(file)
    except ExperimentError as exc:
        _stop(f"The experiment is not valid: {exc}")
    dataset, cache = _open_dataset(experiment.dataset)
    _download_all(dataset, cache)
    questions = dataset.questions[: experiment.limit] if experiment.limit else dataset.questions
    folder = (out or _results_folder(experiment.dataset).parent / "runs") / experiment.name
    settings = get_settings()
    dataset_meta = {
        "name": dataset.name,
        "version": dataset.version,
        "questions_sha256": hashlib.sha256(
            (experiment.dataset / QUESTIONS_FILE).read_bytes()
        ).hexdigest(),
    }
    rows = []
    with get_session_factory()() as session:
        workspace_id, documents = _prepare(session, dataset, cache, owner, timeout_minutes)
        scorer = answers.Scorer(documents)
        for setting in experiment.runs:
            rerank = setting.rerank and setting.searches
            config, provider, prompt = _model_setup(
                setting.model,
                setting.prompt,
                pages=setting.pages,
                rerank=rerank,
                context=setting.context,
            )
            key = setting.key(prompt.version)
            store = RunStore(folder, key)
            meta = {
                "dataset": dataset_meta,
                "settings": setting.fingerprint(),
                "model": {
                    "model": config.model,
                    "digest": model_digest(config),
                    "context_tokens": config.context_tokens,
                },
                "prompt_sha256": prompt.sha256,
                "config_hash": config_hash(),
                "embedding_model": settings.embedding_model,
                "reranker_model": settings.reranker_model if rerank else None,
            }
            try:
                store.start(meta, git_sha or None)
            except ExperimentError as exc:
                _stop(str(exc))
            if retry_errors and (dropped := store.drop_errors()):
                typer.echo(f"{key}: {dropped} errors are asked again")
            service = _answer_service(
                session,
                config,
                provider,
                prompt,
                sources=setting.sources,
                rerank=rerank,
                pages=setting.pages,
            )
            done = store.done()
            todo = [question for question in questions if question.id not in done]
            typer.echo(f"{key}: {len(questions) - len(todo)} done, {len(todo)} to go")
            errors_in_a_row = 0
            for number, question in enumerate(todo, start=1):
                started = time.perf_counter()
                try:
                    result = asyncio.run(
                        answers.answer_question(
                            service,
                            workspace_id,
                            question,
                            documents,
                            setting.repair,
                            setting.context,
                        )
                    )
                    record = answers.record(result, scorer)
                    errors_in_a_row = 0
                except Exception as exc:  # every failure is a result, see experiment.py
                    session.rollback()
                    record = error_record(
                        question.id, question.type, exc, time.perf_counter() - started
                    )
                    errors_in_a_row += 1
                store.add(record)
                state = record["error"] or ("answered" if record["found"] else "not found")
                typer.echo(f"  {number}/{len(todo)} {question.id}: {state}, {record['seconds']} s")
                if errors_in_a_row == STOP_AFTER_ERRORS:
                    _stop(
                        f"{STOP_AFTER_ERRORS} errors in a row. Fix the cause and setting the same "
                        "command with --retry-errors to continue."
                    )
            wanted = {question.id for question in questions}
            records = [r for r in store.records() if r["id"] in wanted]
            rows.append(summary_row(key, records, dataset, len(questions)))
    text = summary(experiment, rows, dataset)
    (folder / "summary.md").write_text(text, encoding="utf-8", newline="\n")
    typer.echo("")
    typer.echo(text)
    typer.echo(f"Written to {folder}")
