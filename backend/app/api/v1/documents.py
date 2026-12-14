from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict

from app.api.deps import CurrentMembership, CurrentUser, DbSession
from app.api.pagination import decode_cursor, encode_cursor
from app.config import get_settings
from app.core.exceptions import DocumentNotFoundError
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.jobs import JobRepository
from app.modules.documents.service import Dispatch, DocumentService
from app.storage import Storage, get_storage
from app.workers.dispatch import dispatch_job

router = APIRouter(tags=["documents"])

DocumentStatus = Literal["uploaded", "processing", "ready", "failed"]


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


class JobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: Literal["queued", "running", "succeeded", "failed"]
    stage: str | None
    attempts: int
    error_code: str | None
    error_message: str | None


class DocumentDetail(DocumentSummary):
    latest_job: JobSummary | None


class UploadResponse(BaseModel):
    document: DocumentSummary
    duplicate: bool


class DocumentList(BaseModel):
    items: list[DocumentSummary]
    next_cursor: str | None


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
        items=[DocumentSummary.model_validate(row) for row in items],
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
        **DocumentSummary.model_validate(document).model_dump(),
        latest_job=JobSummary.model_validate(job) if job else None,
    )


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: UUID, user: CurrentUser, service: Service) -> None:
    """Remove the document, its pages, its jobs and the stored file."""
    service.delete(document_id=document_id, user_id=user.id)
