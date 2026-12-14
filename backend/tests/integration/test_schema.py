from collections.abc import Callable

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentPage, ProcessingJob, User, Workspace
from tests.integration.conftest import build_document

pytestmark = pytest.mark.integration

MakeUser = Callable[[], User]
MakeWorkspace = Callable[[User], Workspace]


def test_email_is_unique_regardless_of_case(db: Session) -> None:
    db.add(User(email="Someone@example.com"))
    db.flush()
    db.add(User(email="someone@EXAMPLE.com"))

    with pytest.raises(IntegrityError, match="uq_users_email_lower"):
        db.flush()


def test_same_file_is_unique_within_a_workspace_only(
    db: Session, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    user = make_user()
    first, second = make_workspace(user), make_workspace(user)
    db.add_all([build_document(first), build_document(second)])
    db.flush()
    db.add(build_document(first))

    with pytest.raises(IntegrityError, match="uq_documents_workspace_id_checksum"):
        db.flush()


def test_only_one_unfinished_job_per_document_and_config(
    db: Session, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    document = build_document(make_workspace(make_user()))
    db.add(document)
    db.flush()
    config_hash = "c" * 64
    db.add_all(
        [
            ProcessingJob(document_id=document.id, config_hash=config_hash, status="failed"),
            ProcessingJob(document_id=document.id, config_hash=config_hash, status="queued"),
        ]
    )
    db.flush()
    db.add(ProcessingJob(document_id=document.id, config_hash=config_hash, status="running"))

    with pytest.raises(IntegrityError, match="uq_processing_jobs_active"):
        db.flush()


def test_deleting_a_document_removes_its_pages_and_jobs(
    db: Session, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    document = build_document(make_workspace(make_user()))
    db.add(document)
    db.flush()
    db.add_all(
        [
            DocumentPage(document_id=document.id, page_number=1, extraction_method="native"),
            ProcessingJob(document_id=document.id, config_hash="c" * 64),
        ]
    )
    db.flush()

    db.delete(document)
    db.flush()

    for model in (Document, DocumentPage, ProcessingJob):
        assert db.scalar(select(func.count()).select_from(model)) == 0
