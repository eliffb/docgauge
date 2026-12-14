import time
from datetime import timedelta
from itertools import batched
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy.orm import Session, sessionmaker

from app.db.repositories.documents import DocumentRepository
from app.db.repositories.indexes import IndexRepository
from app.db.repositories.jobs import ClaimedJob, JobRepository
from app.modules.documents.chunker import Chunk, chunk_pages
from app.modules.documents.config import hash_config
from app.modules.documents.language import detect_language
from app.modules.documents.parsers.base import DocumentParser, ParsedPage, ParseError
from app.modules.documents.service import Dispatch
from app.modules.providers.embedding import Embedder, EmbeddingUnavailableError
from app.storage import Storage

log = structlog.get_logger()

RETRY_BASE_DELAY = timedelta(seconds=30)
# A message older than this is assumed lost. Sending it twice is harmless.
RESEND_AFTER = timedelta(minutes=10)
SWEEP_LIMIT = 500
PROGRESS_INTERVAL_SECONDS = 1.0
# A search may have to wait for one request of a worker. Four texts take 2 to 4 seconds on a CPU.
EMBED_BATCH = 4


def search_text(chunk: Chunk) -> str:
    """The headings say what a sentence such as "It rose by 12%" is about."""
    return "\n\n".join(filter(None, [" > ".join(chunk.heading_path), chunk.content]))


class LeaseLostError(Exception):
    """Another worker owns the job now, or the document was deleted."""


class DocumentProcessor:
    def __init__(
        self,
        *,
        sessions: sessionmaker[Session],
        storage: Storage,
        parser: DocumentParser,
        embedder: Embedder,
        config: dict[str, Any],
        lease: timedelta,
        max_attempts: int,
    ) -> None:
        self._sessions = sessions
        self._storage = storage
        self._parser = parser
        self._embedder = embedder
        self._config = config
        self._lease = lease
        self._max_attempts = max_attempts

    def process(self, job_id: UUID) -> None:
        key: str | None = None
        with self._sessions.begin() as session:
            job = JobRepository(session).claim(job_id, lease=self._lease)
            if job is not None:
                documents = DocumentRepository(session)
                documents.set_status(job.document_id, "processing")
                key = documents.storage_key(job.document_id)
        if job is None:
            log.info("job_skipped", job_id=str(job_id))  # repeated message, nothing to do
            return

        with structlog.contextvars.bound_contextvars(
            job_id=str(job.id), document_id=str(job.document_id), attempt=job.attempt
        ):
            log.info("job_started")
            started = time.monotonic()
            try:
                if key is None:
                    raise LeaseLostError
                pages = self._extract(job, key)
                chunks = chunk_pages(pages)
                embeddings = self._embed(job, chunks, page_count=len(pages))
                self._save(job, pages, chunks, embeddings)
            except LeaseLostError:
                log.warning("job_lease_lost")
            except ParseError as exc:
                log.info("job_failed", error_code=exc.code)
                self._fail(job, code=exc.code, message=exc.message)
            except EmbeddingUnavailableError:
                log.warning("embedding_unavailable")
                self._retry_or_fail(
                    job,
                    code="embedding_unavailable",
                    message="The service that prepares the text for search did not respond.",
                )
            except Exception:
                log.exception("job_error")
                # Details stay in the log. The stored message is shown to the user.
                self._retry_or_fail(
                    job,
                    code="internal_error",
                    message="Processing failed because of an internal error.",
                )
            else:
                log.info(
                    "job_succeeded",
                    pages=len(pages),
                    chunks=len(chunks),
                    ocr_pages=sum(page.extraction_method == "ocr" for page in pages),
                    empty_pages=sum(page.extraction_method == "none" for page in pages),
                    duration_ms=round((time.monotonic() - started) * 1000),
                )

    def _extract(self, job: ClaimedJob, key: str) -> list[ParsedPage]:
        pages: list[ParsedPage] = []
        report_every = min(PROGRESS_INTERVAL_SECONDS, self._lease.total_seconds() / 3)
        with self._storage.local_path(key) as path:
            total = self._parser.count_pages(path)
            self._report(job, done=0, total=total)
            reported_at = time.monotonic()
            for page in self._parser.parse(path):
                pages.append(page)
                if time.monotonic() - reported_at >= report_every:
                    self._report(job, done=len(pages), total=total)
                    reported_at = time.monotonic()
        return pages

    def _embed(self, job: ClaimedJob, chunks: list[Chunk], *, page_count: int) -> list[list[float]]:
        embeddings: list[list[float]] = []
        for batch in batched(chunks, EMBED_BATCH):
            self._report(job, stage="embedding", done=page_count, total=page_count)
            embeddings += self._embedder.embed([search_text(chunk) for chunk in batch])
        return embeddings

    def _report(self, job: ClaimedJob, *, done: int, total: int, stage: str = "extracting") -> None:
        with self._sessions.begin() as session:
            if not JobRepository(session).renew(
                job, lease=self._lease, stage=stage, pages_done=done, pages_total=total
            ):
                raise LeaseLostError

    def _save(
        self,
        job: ClaimedJob,
        pages: list[ParsedPage],
        chunks: list[Chunk],
        embeddings: list[list[float]],
    ) -> None:
        """Result and job status in one transaction: both are visible, or neither."""
        with self._sessions.begin() as session:
            # First, because it locks the job row and proves that the job is still ours.
            if not JobRepository(session).succeed(job):
                raise LeaseLostError
            documents = DocumentRepository(session)
            documents.replace_pages(
                job.document_id,
                [
                    {
                        "page_number": page.page_number,
                        "extracted_text": page.text,
                        "extraction_method": page.extraction_method,
                        "char_count": len(page.text),
                        "layout_data": page.layout,
                    }
                    for page in pages
                ],
            )
            indexes = IndexRepository(session)
            indexes.replace(
                document_id=job.document_id,
                pipeline_config_id=indexes.ensure_config(
                    config_hash=hash_config(self._config), config=self._config
                ),
                language=detect_language(page.text for page in pages),
                chunks=[
                    {
                        "content": chunk.content,
                        "heading_path": list(chunk.heading_path),
                        "page_start": chunk.page_start,
                        "page_end": chunk.page_end,
                        "search_text": search_text(chunk),
                    }
                    for chunk in chunks
                ],
                embeddings=embeddings,
            )
            documents.set_status(job.document_id, "ready", page_count=len(pages))

    def _fail(self, job: ClaimedJob, *, code: str, message: str) -> None:
        with self._sessions.begin() as session:
            if JobRepository(session).fail(job, code=code, message=message):
                DocumentRepository(session).set_status(job.document_id, "failed")

    def _retry_or_fail(self, job: ClaimedJob, *, code: str, message: str) -> None:
        if job.attempt >= self._max_attempts:
            self._fail(job, code=code, message=message)
            return
        delay = RETRY_BASE_DELAY * 2 ** (job.attempt - 1)
        with self._sessions.begin() as session:
            JobRepository(session).retry_later(job, delay=delay, code=code, message=message)


def sweep(*, sessions: sessionmaker[Session], dispatch: Dispatch, max_attempts: int) -> None:
    """Recover jobs that nobody is working on. Runs periodically."""
    with sessions.begin() as session:
        jobs = JobRepository(session)
        failed_documents = jobs.fail_abandoned(max_attempts=max_attempts)
        for document_id in failed_documents:
            DocumentRepository(session).set_status(document_id, "failed")
        requeued = jobs.requeue_abandoned()

    with sessions() as session:
        waiting = JobRepository(session).list_undispatched(
            resend_after=RESEND_AFTER, limit=SWEEP_LIMIT
        )
    for job_id in waiting:
        dispatch(job_id)
        with sessions.begin() as session:
            JobRepository(session).mark_dispatched(job_id)

    if failed_documents or requeued or waiting:
        log.info(
            "sweep_finished",
            failed=len(failed_documents),
            requeued=len(requeued),
            dispatched=len(waiting),
        )
