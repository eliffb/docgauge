from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.documents import get_dispatch
from app.config import get_settings
from app.db.models import Document, ProcessingJob, User, Workspace, WorkspaceMember
from app.db.repositories.jobs import JobRepository
from app.storage.filesystem import FilesystemStorage
from tests.integration.conftest import auth_header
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
    with sessions.begin() as session:
        user, workspace = User(email="a@example.com"), Workspace(name="W")
        session.add_all([user, workspace])
        session.flush()
        session.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id))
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


def test_other_users_cannot_reach_documents(
    client: TestClient,
    user: User,
    workspace: Workspace,
    make_user: MakeUser,
    storage: FilesystemStorage,
    dispatched: list[UUID],
    tmp_path: Path,
) -> None:
    document_id = upload(client, user, workspace.id, text_pdf("Hi")).json()["document"]["id"]
    stranger = auth_header(make_user())
    documents_url = f"/api/v1/workspaces/{workspace.id}/documents"

    for method, url in (
        ("GET", f"/api/v1/documents/{document_id}"),
        ("DELETE", f"/api/v1/documents/{document_id}"),
        ("GET", documents_url),
    ):
        assert client.request(method, url, headers=stranger).status_code == 404
        assert client.request(method, url).status_code == 401
    files = {"file": ("a.pdf", text_pdf("x"), "application/pdf")}
    assert client.post(documents_url, files=files, headers=stranger).status_code == 404

    missing = client.get(f"/api/v1/documents/{uuid4()}", headers=stranger)
    foreign = client.get(f"/api/v1/documents/{document_id}", headers=stranger)
    assert missing.json() == foreign.json()
    assert len(stored_files(tmp_path)) == 1
