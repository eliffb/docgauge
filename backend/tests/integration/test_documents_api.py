from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import QueuePool, func, select, update
from sqlalchemy.orm import Session, sessionmaker
from starlette.types import Receive, Scope, Send

from app.api.v1.documents import get_dispatch
from app.config import get_settings
from app.db.models import Document, DocumentPage, ProcessingJob, User, Workspace, WorkspaceMember
from app.db.repositories.jobs import JobRepository
from app.db.session import get_engine
from app.storage.filesystem import FilesystemStorage
from tests.integration.conftest import auth_header, build_document
from tests.pdfs import text_pdf

pytestmark = pytest.mark.integration

MakeUser = Callable[[], User]
MakeWorkspace = Callable[[User], Workspace]


def upload(
    client: TestClient, user: User, workspace_id: UUID, content: bytes, name: str = "report.pdf"
) -> Response:
    return client.post(
        f"/api/v1/workspaces/{workspace_id}/documents",
        files={"file": (name, content, "application/pdf")},
        headers=auth_header(user),
    )


def add_account(sessions: sessionmaker[Session]) -> tuple[User, Workspace]:
    """Really committed, for tests where requests run in parallel."""
    with sessions.begin() as session:
        user, workspace = User(email="a@example.com"), Workspace(name="W")
        session.add_all([user, workspace])
        session.flush()
        session.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id))
    return user, workspace


def stored_files(root: Path) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file()]


@pytest.fixture
def user(make_user: MakeUser) -> User:
    return make_user()


@pytest.fixture
def workspace(user: User, make_workspace: MakeWorkspace) -> Workspace:
    return make_workspace(user)


def test_upload_stores_file_and_queues_one_job(
    client: TestClient,
    user: User,
    workspace: Workspace,
    storage: FilesystemStorage,
    dispatched: list[UUID],
    tmp_path: Path,
) -> None:
    content = text_pdf("Hello")

    response = upload(client, user, workspace.id, content, name="../özet.pdf")

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["duplicate"] is False
    assert body["document"]["filename"] == "özet.pdf"
    assert body["document"]["status"] == "uploaded"
    (stored,) = stored_files(tmp_path)
    assert stored.read_bytes() == content

    detail = client.get(f"/api/v1/documents/{body['document']['id']}", headers=auth_header(user))
    assert detail.json()["latest_job"]["status"] == "queued"
    assert dispatched == [UUID(detail.json()["latest_job"]["id"])]


def test_same_file_again_returns_the_existing_document(
    client: TestClient,
    user: User,
    workspace: Workspace,
    storage: FilesystemStorage,
    dispatched: list[UUID],
    tmp_path: Path,
) -> None:
    content = text_pdf("Hello")
    first = upload(client, user, workspace.id, content)
    second = upload(client, user, workspace.id, content, name="other-name.pdf")

    assert second.status_code == 200
    assert second.json() == {"document": first.json()["document"], "duplicate": True}
    assert len(stored_files(tmp_path)) == 1
    assert len(dispatched) == 1


def test_simultaneous_uploads_of_one_file_create_one_document(
    app: FastAPI,
    sessions: sessionmaker[Session],
    storage: FilesystemStorage,
    dispatched: list[UUID],
    tmp_path: Path,
) -> None:
    user, workspace = add_account(sessions)
    content = text_pdf("Hello")

    with TestClient(app) as client, ThreadPoolExecutor(10) as pool:
        responses = list(pool.map(lambda _: upload(client, user, workspace.id, content), range(10)))

    assert sorted(r.status_code for r in responses) == [200] * 9 + [202]
    assert len({r.json()["document"]["id"] for r in responses}) == 1
    assert len(stored_files(tmp_path)) == 1
    assert len(dispatched) == 1
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Document)) == 1
        assert session.scalar(select(func.count()).select_from(ProcessingJob)) == 1


def test_rejected_files_leave_nothing_behind(
    client: TestClient,
    user: User,
    workspace: Workspace,
    storage: FilesystemStorage,
    dispatched: list[UUID],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = upload(client, user, workspace.id, b"MZ this is a program")
    empty = upload(client, user, workspace.id, b"")
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 100)
    large = upload(client, user, workspace.id, b"%PDF-" + b"x" * 200)

    assert (fake.status_code, fake.json()["code"]) == (415, "not_a_pdf")
    assert (empty.status_code, empty.json()["code"]) == (415, "not_a_pdf")
    assert (large.status_code, large.json()["code"]) == (413, "file_too_large")
    assert fake.headers["content-type"] == "application/problem+json"
    assert stored_files(tmp_path) == []
    assert dispatched == []


def test_upload_succeeds_when_the_queue_is_down(
    app: FastAPI,
    client: TestClient,
    user: User,
    workspace: Workspace,
    storage: FilesystemStorage,
    db: Session,
) -> None:
    def broken(_: UUID) -> None:
        raise ConnectionError

    app.dependency_overrides[get_dispatch] = lambda: broken

    response = upload(client, user, workspace.id, text_pdf("Hello"))

    assert response.status_code == 202
    job = JobRepository(db).latest_for_document(UUID(response.json()["document"]["id"]))
    assert job is not None
    assert (job.status, job.dispatched_at) == ("queued", None)  # left for the sweeper


def test_list_pages_through_all_documents(
    client: TestClient,
    user: User,
    workspace: Workspace,
    storage: FilesystemStorage,
    dispatched: list[UUID],
) -> None:
    uploaded = {
        upload(client, user, workspace.id, text_pdf(f"Document {n}")).json()["document"]["id"]
        for n in range(5)
    }
    url = f"/api/v1/workspaces/{workspace.id}/documents"
    seen: list[str] = []
    params: dict[str, str | int] = {"limit": 2}
    while True:
        body = client.get(url, params=params, headers=auth_header(user)).json()
        seen += [item["id"] for item in body["items"]]
        if body["next_cursor"] is None:
            break
        params["cursor"] = body["next_cursor"]

    assert len(seen) == 5
    assert set(seen) == uploaded
    ready = client.get(url, params={"status": "ready"}, headers=auth_header(user))
    assert ready.json()["items"] == []
    for cursor in ("nonsense", "!!", "bm9wZQ=="):
        bad = client.get(url, params={"cursor": cursor}, headers=auth_header(user))
        assert (bad.status_code, bad.json()["code"]) == (400, "invalid_cursor")


def test_delete_removes_row_and_file(
    client: TestClient,
    user: User,
    workspace: Workspace,
    storage: FilesystemStorage,
    dispatched: list[UUID],
    tmp_path: Path,
) -> None:
    document_id = upload(client, user, workspace.id, text_pdf("Hi")).json()["document"]["id"]
    url = f"/api/v1/documents/{document_id}"

    assert client.delete(url, headers=auth_header(user)).status_code == 204
    assert client.get(url, headers=auth_header(user)).status_code == 404
    assert stored_files(tmp_path) == []


def test_pages_are_listed_in_order(
    client: TestClient, db: Session, user: User, workspace: Workspace
) -> None:
    document = build_document(workspace)
    db.add(document)
    db.flush()
    db.add_all(
        DocumentPage(
            document_id=document.id,
            page_number=n,
            extracted_text=f"p{n}",
            extraction_method="native",
            char_count=2,
        )
        for n in (3, 1, 2)
    )
    db.flush()

    def get(**params: int) -> tuple[list[str], int | None]:
        url = f"/api/v1/documents/{document.id}/pages"
        body = client.get(url, params=params, headers=auth_header(user)).json()
        return [item["extracted_text"] for item in body["items"]], body["next_page"]

    assert get() == (["p1", "p2", "p3"], None)
    assert get(limit=2) == (["p1", "p2"], 3)
    assert get(limit=2, from_page=3) == (["p3"], None)
    assert get(from_page=99) == ([], None)


def test_file_can_be_read_whole_or_in_parts(
    client: TestClient,
    user: User,
    workspace: Workspace,
    storage: FilesystemStorage,
    dispatched: list[UUID],
) -> None:
    content = text_pdf("Hello")
    uploaded = upload(client, user, workspace.id, content, name="özet.pdf").json()
    url = f"/api/v1/documents/{uploaded['document']['id']}/file"

    whole = client.get(url, headers=auth_header(user))
    part = client.get(url, headers=auth_header(user) | {"Range": "bytes=0-4"})

    assert (whole.status_code, whole.content) == (200, content)
    assert whole.headers["content-type"] == "application/pdf"
    assert whole.headers["x-content-type-options"] == "nosniff"
    assert whole.headers["content-disposition"] == "inline; filename*=utf-8''%C3%B6zet.pdf"
    assert (part.status_code, part.content) == (206, b"%PDF-")


def test_database_connection_is_free_while_a_file_is_sent(
    app: FastAPI,
    sessions: sessionmaker[Session],
    storage: FilesystemStorage,
    dispatched: list[UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, workspace = add_account(sessions)
    in_use: list[int] = []
    send_file = FileResponse.__call__

    async def spy(self: FileResponse, scope: Scope, receive: Receive, send: Send) -> None:
        pool = get_engine().pool
        assert isinstance(pool, QueuePool)
        in_use.append(pool.checkedout())
        await send_file(self, scope, receive, send)

    monkeypatch.setattr(FileResponse, "__call__", spy)
    with TestClient(app) as client:
        uploaded = upload(client, user, workspace.id, text_pdf("Hello")).json()
        url = f"/api/v1/documents/{uploaded['document']['id']}/file"
        assert client.get(url, headers=auth_header(user)).status_code == 200

    assert in_use == [0]


def test_failed_document_can_be_processed_again_only_once(
    app: FastAPI,
    sessions: sessionmaker[Session],
    storage: FilesystemStorage,
    dispatched: list[UUID],
) -> None:
    user, workspace = add_account(sessions)
    headers = auth_header(user)
    with TestClient(app) as client, ThreadPoolExecutor(10) as pool:
        uploaded = upload(client, user, workspace.id, text_pdf("Hello")).json()
        url = f"/api/v1/documents/{uploaded['document']['id']}"
        too_early = client.post(f"{url}/process", headers=headers)
        assert (too_early.status_code, too_early.json()["code"]) == (409, "nothing_to_process")

        with sessions.begin() as session:
            session.execute(update(ProcessingJob).values(status="failed"))
            session.execute(update(Document).values(status="failed"))
        responses = list(
            pool.map(lambda _: client.post(f"{url}/process", headers=headers), range(10))
        )

        assert sorted(r.status_code for r in responses) == [202] + [409] * 9
        (job,) = (r.json() for r in responses if r.status_code == 202)
        assert (job["status"], job["attempts"]) == ("queued", 0)
        assert dispatched[1:] == [UUID(job["id"])]
        detail = client.get(url, headers=headers).json()
        assert (detail["status"], detail["latest_job"]["id"]) == ("uploaded", job["id"])
        assert client.get(f"/api/v1/jobs/{job['id']}", headers=headers).json()["id"] == job["id"]


def test_outdated_document_can_be_processed_again(
    app: FastAPI,
    sessions: sessionmaker[Session],
    storage: FilesystemStorage,
    dispatched: list[UUID],
) -> None:
    user, workspace = add_account(sessions)
    headers = auth_header(user)

    def finish_job(**values: str) -> None:
        with sessions.begin() as session:
            session.execute(
                update(ProcessingJob).values(status="succeeded", completed_at=func.now(), **values)
            )
            session.execute(update(Document).values(status="ready"))

    with TestClient(app) as client:
        uploaded = upload(client, user, workspace.id, text_pdf("Hello")).json()
        url = f"/api/v1/documents/{uploaded['document']['id']}"
        finish_job()
        assert client.get(url, headers=headers).json()["outdated"] is False
        assert client.post(f"{url}/process", headers=headers).status_code == 409

        finish_job(config_hash="0" * 64)  # made with other settings
        assert client.get(url, headers=headers).json()["outdated"] is True
        assert client.post(f"{url}/process", headers=headers).status_code == 202
        assert client.post(f"{url}/process", headers=headers).status_code == 409


def test_a_job_claimed_while_the_document_is_read_shows_its_progress(
    client: TestClient,
    user: User,
    workspace: Workspace,
    storage: FilesystemStorage,
    dispatched: list[UUID],
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A worker claims the job between the two queries of GET /documents/{id} (seen in CI)."""
    document_id = UUID(
        upload(client, user, workspace.id, text_pdf("Hello")).json()["document"]["id"]
    )
    # Requeued after a lost worker: no stage, but the page count of the attempt before.
    db.execute(update(ProcessingJob).values(pages_total=100))
    latest_for_document = JobRepository.latest_for_document

    def claimed_meanwhile(self: JobRepository, document_id: UUID) -> ProcessingJob | None:
        job = latest_for_document(self, document_id)
        db.execute(
            update(ProcessingJob)
            .values(status="running", stage="extracting", pages_done=3)
            .execution_options(synchronize_session=False)
        )
        return job

    monkeypatch.setattr(JobRepository, "latest_for_document", claimed_meanwhile)

    response = client.get(f"/api/v1/documents/{document_id}", headers=auth_header(user))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["progress"] == {"stage": "extracting", "pages_done": 3, "pages_total": 100}
    assert body["latest_job"]["status"] == "running"
