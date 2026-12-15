from collections.abc import Callable, Iterator
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.documents import Progress, summarize
from app.db.models import (
    ChunkEmbedding1024,
    Document,
    DocumentChunk,
    DocumentIndex,
    DocumentPage,
    PipelineConfig,
    ProcessingJob,
    Workspace,
)
from app.db.repositories.jobs import JobRepository
from app.modules.documents import processor
from app.modules.documents.parsers.base import DocumentParser, ParsedPage
from app.modules.documents.parsers.ocr import TesseractOcr
from app.modules.documents.parsers.pdfium import PdfiumParser
from app.modules.documents.processor import EMBED_BATCH, DocumentProcessor, sweep
from app.modules.providers.inference import DIMENSIONS, Embedder, InferenceUnavailableError
from app.storage.filesystem import FilesystemStorage
from tests.pdfs import CORRUPTED_PDF, text_pdf

pytestmark = pytest.mark.integration

LEASE = timedelta(minutes=2)
MAX_ATTEMPTS = 3
CONFIG = {"chunker": "test"}
Sessions = sessionmaker[Session]


class RecordingEmbedder:
    """Remembers the texts and returns a vector that tells which one it belongs to."""

    def __init__(self, error: Exception | None = None) -> None:
        self.batches: list[list[str]] = []
        self._error = error

    def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
        if self._error:
            raise self._error
        first = sum(map(len, self.batches))
        self.batches.append(texts)
        return [[float(first + n)] + [0.0] * (DIMENSIONS - 1) for n in range(len(texts))]


class HookParser:
    """Returns one page, after running code in the middle of processing."""

    name = "hook"
    version = "1"

    def __init__(self, hook: Callable[[], None], text: str = "from hook") -> None:
        self._hook = hook
        self._text = text

    def count_pages(self, path: Path) -> int:
        return 1

    def parse(self, path: Path) -> Iterator[ParsedPage]:
        self._hook()
        yield ParsedPage(1, self._text)


@pytest.fixture
def files(tmp_path: Path) -> FilesystemStorage:
    return FilesystemStorage(tmp_path)


@pytest.fixture
def add_job(sessions: Sessions, files: FilesystemStorage) -> Callable[[bytes], UUID]:
    def _add_job(content: bytes) -> UUID:
        document_id = uuid4()
        key = f"w/{document_id}/original.pdf"
        files.put(key, BytesIO(content))
        with sessions.begin() as session:
            workspace = Workspace(name="W")
            session.add(workspace)
            session.flush()
            session.add(
                Document(
                    id=document_id,
                    workspace_id=workspace.id,
                    filename="a.pdf",
                    storage_key=key,
                    mime_type="application/pdf",
                    file_size=len(content),
                    checksum="a" * 64,
                )
            )
            session.flush()
            return JobRepository(session).add(document_id=document_id, config_hash="c" * 64).id

    return _add_job


@pytest.fixture
def run(sessions: Sessions, files: FilesystemStorage) -> Callable[..., None]:
    def _run(
        job_id: UUID,
        parser: DocumentParser | None = None,
        config: dict[str, Any] | None = None,
        embedder: Embedder | None = None,
    ) -> None:
        DocumentProcessor(
            sessions=sessions,
            storage=files,
            parser=parser or PdfiumParser(max_pages=10, ocr=TesseractOcr()),
            embedder=embedder or RecordingEmbedder(),
            config=config or CONFIG,
            lease=LEASE,
            max_attempts=MAX_ATTEMPTS,
        ).process(job_id)

    return _run


def load(sessions: Sessions, job_id: UUID) -> tuple[ProcessingJob, Document, list[DocumentPage]]:
    with sessions() as session:
        job = session.get_one(ProcessingJob, job_id)
        document = session.get_one(Document, job.document_id)
        pages = session.scalars(
            select(DocumentPage)
            .where(DocumentPage.document_id == document.id)
            .order_by(DocumentPage.page_number)
        )
        return job, document, list(pages)


def load_chunks(sessions: Sessions) -> list[tuple[dict[str, Any], int, str]]:
    """(config, number, content) of every chunk, oldest configuration first."""
    with sessions() as session:
        rows = session.execute(
            select(PipelineConfig.config, DocumentChunk.chunk_index, DocumentChunk.content)
            .join(DocumentIndex, DocumentIndex.pipeline_config_id == PipelineConfig.id)
            .join(DocumentChunk, DocumentChunk.document_index_id == DocumentIndex.id)
            .order_by(PipelineConfig.created_at, DocumentChunk.chunk_index)
        )
        return [(row.config, row.chunk_index, row.content) for row in rows]


def change_job(sessions: Sessions, job_id: UUID, **values: object) -> None:
    with sessions.begin() as session:
        session.execute(update(ProcessingJob).where(ProcessingJob.id == job_id).values(**values))


def expire_lease(sessions: Sessions, job_id: UUID) -> None:
    change_job(sessions, job_id, lease_expires_at=func.now() - timedelta(seconds=1))


def run_sweep(sessions: Sessions) -> list[UUID]:
    sent: list[UUID] = []
    sweep(sessions=sessions, dispatch=sent.append, max_attempts=MAX_ATTEMPTS)
    return sent


def test_pages_are_saved_and_document_becomes_ready(
    sessions: Sessions, add_job: Callable[[bytes], UUID], run: Callable[..., None]
) -> None:
    job_id = add_job(text_pdf("Merhaba dünya", ""))

    run(job_id)
    run(job_id)  # a repeated queue message changes nothing

    job, document, pages = load(sessions, job_id)
    assert (job.status, job.attempts) == ("succeeded", 1)
    assert (document.status, document.page_count) == ("ready", 2)
    assert [(p.page_number, p.extraction_method) for p in pages] == [(1, "native"), (2, "none")]
    assert pages[0].extracted_text.strip() == "Merhaba dünya"


def test_bad_pdf_fails_without_retry(
    sessions: Sessions, add_job: Callable[[bytes], UUID], run: Callable[..., None]
) -> None:
    job_id = add_job(CORRUPTED_PDF)

    run(job_id)

    job, document, pages = load(sessions, job_id)
    assert (job.status, job.error_code, job.attempts) == ("failed", "pdf_corrupted", 1)
    assert document.status == "failed"
    assert pages == []


def test_unexpected_error_is_retried_then_fails(
    sessions: Sessions, add_job: Callable[[bytes], UUID], run: Callable[..., None]
) -> None:
    def broken() -> None:
        raise ConnectionError("password=hunter2")

    job_id = add_job(text_pdf("x"))
    for attempt in range(1, MAX_ATTEMPTS):
        run(job_id, HookParser(broken))
        job, _, _ = load(sessions, job_id)
        assert (job.status, job.attempts, job.dispatched_at) == ("queued", attempt, None)
        assert run_sweep(sessions) == []  # still waiting for its delay
        change_job(sessions, job_id, available_at=func.now())
        assert run_sweep(sessions) == [job_id]

    run(job_id, HookParser(broken))

    job, document, _ = load(sessions, job_id)
    assert (job.status, job.error_code) == ("failed", "internal_error")
    assert "hunter2" not in (job.error_message or "")
    assert document.status == "failed"


def test_abandoned_job_is_recovered(
    sessions: Sessions, add_job: Callable[[bytes], UUID], run: Callable[..., None]
) -> None:
    job_id = add_job(text_pdf("Recovered"))
    with sessions.begin() as session:  # a worker takes the job and dies
        JobRepository(session).claim(job_id, lease=LEASE)

    change_job(sessions, job_id, dispatched_at=func.now())
    assert run_sweep(sessions) == []  # the lease is still valid
    expire_lease(sessions, job_id)
    assert run_sweep(sessions) == [job_id]
    assert run_sweep(sessions) == []  # already sent

    run(job_id)
    job, document, pages = load(sessions, job_id)
    assert (job.status, job.attempts) == ("succeeded", 2)
    assert (document.status, len(pages)) == ("ready", 1)


def test_job_that_keeps_killing_workers_is_given_up(
    sessions: Sessions, add_job: Callable[[bytes], UUID]
) -> None:
    job_id = add_job(text_pdf("x"))
    change_job(sessions, job_id, status="running", attempts=MAX_ATTEMPTS)
    expire_lease(sessions, job_id)

    assert run_sweep(sessions) == []

    job, document, _ = load(sessions, job_id)
    assert (job.status, job.error_code) == ("failed", "worker_lost")
    assert document.status == "failed"


def test_slow_worker_cannot_overwrite_the_newer_result(
    sessions: Sessions, add_job: Callable[[bytes], UUID], run: Callable[..., None]
) -> None:
    job_id = add_job(text_pdf("x"))

    def another_worker_finishes_first() -> None:
        expire_lease(sessions, job_id)
        run_sweep(sessions)
        run(job_id, HookParser(lambda: None, text="new"))

    run(job_id, HookParser(another_worker_finishes_first, text="old"))

    job, _, pages = load(sessions, job_id)
    assert (job.status, job.attempts) == ("succeeded", 2)
    assert [page.extracted_text for page in pages] == ["new"]
    assert load_chunks(sessions) == [(CONFIG, 0, "new")]


def test_document_deleted_while_processing(
    sessions: Sessions, add_job: Callable[[bytes], UUID], run: Callable[..., None]
) -> None:
    job_id = add_job(text_pdf("x"))

    def delete_document() -> None:
        with sessions.begin() as session:
            job = session.get_one(ProcessingJob, job_id)
            session.delete(session.get_one(Document, job.document_id))

    run(job_id, HookParser(delete_document))

    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(DocumentPage)) == 0


class SlowParser(HookParser):
    """Three pages. The hook runs before each of them."""

    def count_pages(self, path: Path) -> int:
        return 3

    def parse(self, path: Path) -> Iterator[ParsedPage]:
        for number in range(1, 4):
            self._hook()
            yield ParsedPage(number, "text")


def test_progress_is_visible_while_processing(
    sessions: Sessions,
    add_job: Callable[[bytes], UUID],
    run: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(processor, "PROGRESS_INTERVAL_SECONDS", 0)
    job_id = add_job(text_pdf("x"))
    seen: list[object] = []

    def look() -> None:
        _, document, _ = load(sessions, job_id)
        with sessions() as session:
            (summary,) = summarize([document], session)
        assert summary.status == "processing"
        assert summary.progress is not None
        seen.append((summary.progress.pages_done, summary.progress.pages_total))

    run(job_id, SlowParser(look))

    assert seen == [(0, 3), (1, 3), (2, 3)]
    _, document, _ = load(sessions, job_id)
    with sessions() as session:
        assert summarize([document], session)[0].progress is None


def test_chunks_are_kept_per_configuration(
    sessions: Sessions, add_job: Callable[[bytes], UUID], run: Callable[..., None]
) -> None:
    job_id = add_job(text_pdf("x"))
    other = {"chunker": "other"}

    def process_again(text: str, config: dict[str, Any]) -> None:
        change_job(sessions, job_id, status="queued")
        run(job_id, HookParser(lambda: None, text=text), config)

    process_again("first", CONFIG)
    process_again("second", CONFIG)  # replaces the chunks of the same configuration
    process_again("third", other)  # and leaves them alone for another one

    assert load_chunks(sessions) == [(CONFIG, 0, "second"), (other, 0, "third")]


def test_document_without_text_has_an_empty_index(
    sessions: Sessions, add_job: Callable[[bytes], UUID], run: Callable[..., None]
) -> None:
    run(add_job(text_pdf("")))

    assert load_chunks(sessions) == []
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(DocumentIndex)) == 1


class ReportParser(HookParser):
    """Markdown that gives more chunks than fit into one request."""

    def parse(self, path: Path) -> Iterator[ParsedPage]:
        sections = [f"## Bölüm {n}\n\n{f'Metin {n}. ' * 50}" for n in range(EMBED_BATCH + 2)]
        yield ParsedPage(1, "# Rapor\n\n" + "\n\n".join(sections), layout={"format": "markdown"})


def test_every_chunk_gets_its_own_embedding(
    sessions: Sessions, add_job: Callable[[bytes], UUID], run: Callable[..., None]
) -> None:
    embedder = RecordingEmbedder()

    run(add_job(text_pdf("x")), ReportParser(lambda: None), embedder=embedder)

    assert [len(batch) for batch in embedder.batches] == [EMBED_BATCH, 2]
    with sessions() as session:
        rows = session.execute(
            select(DocumentChunk.chunk_index, DocumentChunk.content, ChunkEmbedding1024.embedding)
            .join(ChunkEmbedding1024, ChunkEmbedding1024.chunk_id == DocumentChunk.id)
            .order_by(DocumentChunk.chunk_index)
        ).all()
    texts = [text for batch in embedder.batches for text in batch]
    assert [row.embedding[0] for row in rows] == list(range(len(texts)))
    assert all(row.content in text for row, text in zip(rows, texts, strict=True))
    assert texts[0].startswith("# Rapor\n\n## Bölüm 0")  # nothing above it
    assert texts[1].startswith("Rapor\n\n## Bölüm 1")


def test_nothing_is_saved_while_the_embedding_service_is_down(
    sessions: Sessions, add_job: Callable[[bytes], UUID], run: Callable[..., None]
) -> None:
    job_id = add_job(text_pdf("x"))

    for _ in range(MAX_ATTEMPTS):
        change_job(sessions, job_id, available_at=func.now())
        run(job_id, embedder=RecordingEmbedder(InferenceUnavailableError()))

    job, document, pages = load(sessions, job_id)
    assert (job.status, job.error_code) == ("failed", "embedding_unavailable")
    assert (document.status, pages) == ("failed", [])


def test_preparing_for_search_is_visible(
    sessions: Sessions, add_job: Callable[[bytes], UUID], run: Callable[..., None]
) -> None:
    job_id = add_job(text_pdf("x", "y"))
    seen: list[object] = []

    class LookingEmbedder(RecordingEmbedder):
        def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
            _, document, _ = load(sessions, job_id)
            with sessions() as session:
                seen.append(summarize([document], session)[0].progress)
            return super().embed(texts)

    run(job_id, embedder=LookingEmbedder())

    assert seen == [Progress(stage="embedding", pages_done=2, pages_total=2)]
