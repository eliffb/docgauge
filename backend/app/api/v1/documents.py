from collections.abc import Iterator
from contextlib import ExitStack
from datetime import datetime
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.api.deps import CurrentMembership, CurrentUser, DbSession
from app.api.pagination import decode_cursor, encode_cursor
from app.api.v1.jobs import JobDetail, JobSummary
from app.config import get_settings
from app.core.exceptions import DocumentNotFoundError
from app.db.models import Document
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.jobs import JobRepository
from app.modules.documents.config import config_hash
from app.modules.documents.service import Dispatch, DocumentService
from app.storage import Storage, get_storage
from app.workers.dispatch import dispatch_job

router = APIRouter(tags=["documents"])

DocumentStatus = Literal["uploaded", "processing", "ready", "failed"]
ExtractionMethod = Literal["native", "ocr", "none"]


class Progress(BaseModel):
    stage: Literal["extracting", "embedding"]
    pages_done: int
    pages_total: int


class DocumentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    filename: str
    file_size: int
    page_count: int | None
    status: DocumentStatus
    created_at: datetime
    updated_at: datetime
    progress: Progress | None = None  # only while a worker is reading the document


class DocumentDetail(DocumentSummary):
    latest_job: JobSummary | None
    # Ready, but made with older settings. POST /process brings it up to date.
    outdated: bool


class UploadResponse(BaseModel):
    document: DocumentSummary
    duplicate: bool


class DocumentList(BaseModel):
    items: list[DocumentSummary]
    next_cursor: str | None


class Page(BaseModel):
    page_number: int
    extracted_text: str
    format: Literal["text", "markdown"]
    extraction_method: ExtractionMethod
    char_count: int


class PageList(BaseModel):
    items: list[Page]
    next_page: int | None


def summarize(documents: list[Document], db: Session) -> list[DocumentSummary]:
    """Adds the progress with one query for the whole list."""
    running = JobRepository(db).running_for_documents([document.id for document in documents])
    result = []
    for document in documents:
        summary = DocumentSummary.model_validate(document)
        job = running.get(document.id)
        if job is not None and job.pages_total is not None:
            summary.progress = Progress.model_validate(
                {
                    "stage": job.stage,
                    "pages_done": job.pages_done,
                    "pages_total": job.pages_total,
                }
            )
        result.append(summary)
    return result


def get_dispatch() -> Dispatch:
    return dispatch_job


def get_document_service(
    db: DbSession,
    storage: Annotated[Storage, Depends(get_storage)],
    dispatch: Annotated[Dispatch, Depends(get_dispatch)],
) -> DocumentService:
    return DocumentService(
        session=db,
        storage=storage,
        dispatch=dispatch,
        max_upload_bytes=get_settings().max_upload_bytes,
    )


Service = Annotated[DocumentService, Depends(get_document_service)]


def get_after_response() -> Iterator[ExitStack]:
    """Contexts entered here stay open until the whole response has been sent."""
    with ExitStack() as stack:
        yield stack


@router.post(
    "/workspaces/{workspace_id}/documents",
    status_code=202,
    responses={200: {"model": UploadResponse, "description": "The workspace already has it"}},
)
def upload_document(
    membership: CurrentMembership, file: UploadFile, service: Service, response: Response
) -> UploadResponse:
    """Store a PDF and queue it for processing. The same file is stored only once."""
    result = service.upload(
        workspace_id=membership.workspace_id, filename=file.filename, source=file.file
    )
    if result.duplicate:
        response.status_code = 200
    return UploadResponse(
        document=DocumentSummary.model_validate(result.document), duplicate=result.duplicate
    )


@router.get("/workspaces/{workspace_id}/documents")
def list_documents(
    membership: CurrentMembership,
    db: DbSession,
    status: DocumentStatus | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> DocumentList:
    """Newest first. Pass next_cursor back to get the following page."""
    rows = DocumentRepository(db).list_page(
        workspace_id=membership.workspace_id,
        status=status,
        after=decode_cursor(cursor) if cursor else None,
        limit=limit + 1,  # one extra row tells us whether another page exists
    )
    items = rows[:limit]
    has_more = len(rows) > limit
    return DocumentList(
        items=summarize(items, db),
        next_cursor=encode_cursor(items[-1].created_at, items[-1].id) if has_more else None,
    )


@router.get("/documents/{document_id}")
def get_document(document_id: UUID, user: CurrentUser, db: DbSession) -> DocumentDetail:
    """The document with the state of its latest processing job."""
    document = DocumentRepository(db).get_for_user(document_id=document_id, user_id=user.id)
    if document is None:
        raise DocumentNotFoundError
    job = JobRepository(db).latest_for_document(document.id)
    return DocumentDetail(
        **summarize([document], db)[0].model_dump(),
        latest_job=JobSummary.model_validate(job) if job else None,
        outdated=document.status == "ready"
        and job is not None
        and job.config_hash != config_hash(),
    )


@router.get("/documents/{document_id}/pages")
def list_pages(
    document_id: UUID,
    user: CurrentUser,
    db: DbSession,
    from_page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PageList:
    """Page texts in order. Empty until the document has been processed once."""
    documents = DocumentRepository(db)
    if documents.get_for_user(document_id=document_id, user_id=user.id) is None:
        raise DocumentNotFoundError
    rows = documents.list_pages(document_id, from_page=from_page, limit=limit + 1)
    return PageList(
        items=[
            Page(
                page_number=row.page_number,
                extracted_text=row.extracted_text,
                format=row.layout_data.get("format", "text"),
                extraction_method=cast(ExtractionMethod, row.extraction_method),
                char_count=row.char_count,
            )
            for row in rows[:limit]
        ],
        next_page=rows[limit].page_number if len(rows) > limit else None,
    )


@router.get(
    "/documents/{document_id}/file",
    response_class=FileResponse,
    responses={200: {"content": {"application/pdf": {}}}},
)
def get_file(
    document_id: UUID,
    user: CurrentUser,
    db: DbSession,
    storage: Annotated[Storage, Depends(get_storage)],
    after_response: Annotated[ExitStack, Depends(get_after_response)],
) -> FileResponse:
    """The original PDF. Supports Range requests, so a viewer can load it piece by piece."""
    document = DocumentRepository(db).get_for_user(document_id=document_id, user_id=user.id)
    if document is None:
        raise DocumentNotFoundError
    return FileResponse(
        after_response.enter_context(storage.local_path(document.storage_key)),
        media_type="application/pdf",
        filename=document.filename,
        content_disposition_type="inline",
        # nosniff: the browser must never treat an uploaded file as a web page.
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private"},
    )


@router.post("/documents/{document_id}/process", status_code=202)
def process_document(document_id: UUID, user: CurrentUser, service: Service) -> JobDetail:
    """Process a failed or outdated document again. 409 if there is nothing to do."""
    return JobDetail.model_validate(service.reprocess(document_id=document_id, user_id=user.id))


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: UUID, user: CurrentUser, service: Service) -> None:
    """Remove the document, its pages, its jobs and the stored file."""
    service.delete(document_id=document_id, user_id=user.id)
