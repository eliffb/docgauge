import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import BinaryIO
from uuid import UUID, uuid4

import structlog
from sqlalchemy.orm import Session

from app.core.exceptions import (
    DocumentNotFoundError,
    FileTooLargeError,
    NotAPdfError,
    NothingToProcessError,
    UploadConflictError,
)
from app.db.models import Document, ProcessingJob
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.jobs import JobRepository
from app.modules.documents.config import config_hash
from app.storage import Storage

log = structlog.get_logger()

# Tells a worker about a job. May fail: the sweeper finds jobs without a message.
Dispatch = Callable[[UUID], None]

CHUNK = 1024 * 1024
PDF_SIGNATURE = b"%PDF-"
SIGNATURE_WINDOW = 1024  # readers accept some bytes before the signature


@dataclass(frozen=True)
class UploadResult:
    document: Document
    duplicate: bool


def clean_filename(raw: str | None) -> str:
    """Only for display. The storage path never contains it."""
    name = re.split(r"[\\/]", raw or "")[-1]
    name = "".join(char for char in name if char.isprintable()).strip()
    return name[-255:] or "document.pdf"


def _inspect(source: BinaryIO, *, max_bytes: int) -> tuple[str, int]:
    """Checksum and size, read in pieces so the file never sits in memory as a whole."""
    digest = hashlib.sha256()
    size = 0
    source.seek(0)
    if PDF_SIGNATURE not in source.read(SIGNATURE_WINDOW):
        raise NotAPdfError
    source.seek(0)
    while chunk := source.read(CHUNK):
        size += len(chunk)
        if size > max_bytes:
            raise FileTooLargeError
        digest.update(chunk)
    source.seek(0)
    return digest.hexdigest(), size


class DocumentService:
    def __init__(
        self, *, session: Session, storage: Storage, dispatch: Dispatch, max_upload_bytes: int
    ) -> None:
        self._session = session
        self._storage = storage
        self._dispatch = dispatch
        self._max_upload_bytes = max_upload_bytes
        self._documents = DocumentRepository(session)
        self._jobs = JobRepository(session)

    def upload(self, *, workspace_id: UUID, filename: str | None, source: BinaryIO) -> UploadResult:
        checksum, size = _inspect(source, max_bytes=self._max_upload_bytes)
        existing = self._documents.find_by_checksum(workspace_id=workspace_id, checksum=checksum)
        if existing is not None:
            return UploadResult(existing, duplicate=True)

        document_id = uuid4()
        key = f"{workspace_id}/{document_id}/original.pdf"
        # File first: a file without a row is invisible garbage, but a row without a file is
        # a broken document.
        self._storage.put(key, source)
        job_id: UUID | None = None
        try:
            document = self._documents.add_unless_duplicate(
                id=document_id,
                workspace_id=workspace_id,
                filename=clean_filename(filename),
                storage_key=key,
                mime_type="application/pdf",
                file_size=size,
                checksum=checksum,
            )
            if document is not None:
                job_id = self._jobs.add(document_id=document.id, config_hash=config_hash()).id
                self._session.commit()
        except BaseException:
            self._session.rollback()
            self._storage.delete(key)
            raise

        if document is None or job_id is None:
            # Another upload of the same file won between our check and our insert.
            self._storage.delete(key)
            existing = self._documents.find_by_checksum(
                workspace_id=workspace_id, checksum=checksum
            )
            if existing is None:
                raise UploadConflictError
            return UploadResult(existing, duplicate=True)

        log.info("document_uploaded", document_id=str(document.id), job_id=str(job_id), size=size)
        self._dispatch_job(job_id)
        return UploadResult(document, duplicate=False)

    def _dispatch_job(self, job_id: UUID) -> None:
        """Only after commit: otherwise a fast worker would not find the row yet."""
        try:
            self._dispatch(job_id)
        except Exception as exc:
            log.warning("dispatch_failed", job_id=str(job_id), error_type=type(exc).__name__)
            return
        self._jobs.mark_dispatched(job_id)
        self._session.commit()

    def reprocess(self, *, document_id: UUID, user_id: UUID) -> ProcessingJob:
        """Give the document a new job. Old jobs stay as history, old pages until it succeeds."""
        if self._documents.get_for_user(document_id=document_id, user_id=user_id) is None:
            raise DocumentNotFoundError
        if not self._documents.restart(document_id, config_hash=config_hash()):
            raise NothingToProcessError
        job = self._jobs.add(document_id=document_id, config_hash=config_hash())
        self._session.commit()
        log.info("document_reprocessed", document_id=str(document_id), job_id=str(job.id))
        self._dispatch_job(job.id)
        return job

    def delete(self, *, document_id: UUID, user_id: UUID) -> None:
        document = self._documents.get_for_user(document_id=document_id, user_id=user_id)
        if document is None:
            raise DocumentNotFoundError
        key = document.storage_key
        self._session.delete(document)
        self._session.commit()
        try:
            self._storage.delete(key)
        except OSError as exc:
            # The document is gone for the user; the leftover file is ours to clean up.
            log.error("file_delete_failed", storage_key=key, error_type=type(exc).__name__)
