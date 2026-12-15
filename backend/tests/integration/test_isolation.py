"""Every endpoint that takes an id must hide other users' data.

The endpoints come from the application itself, so a new one is checked without changing this file.
"""

from collections.abc import Callable
from contextlib import nullcontext
from io import BytesIO
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.chat import get_session_opener
from app.api.v1.search import get_embedder
from app.config import get_settings
from app.db.models import User, Workspace
from app.db.repositories.chat import ChatRepository
from app.db.repositories.jobs import JobRepository
from app.modules.providers.llm.config import ModelConfig
from app.storage.filesystem import FilesystemStorage
from tests.integration.conftest import auth_header, build_document
from tests.integration.test_evaluation import Embedder
from tests.pdfs import text_pdf

pytestmark = pytest.mark.integration

PUBLIC = {"/api/v1/health/live", "/api/v1/health/ready", "/api/v1/auth/login"}
# The id names a server setting that every user shares, not something a user owns.
SHARED = {"/api/v1/models/{model_id}/health"}
Endpoint = tuple[str, str]


def endpoints(app: FastAPI) -> list[Endpoint]:
    return [
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    ]


def call(
    client: TestClient, endpoint: Endpoint, ids: dict[str, UUID | str], headers: dict[str, str]
) -> tuple[int, object]:
    method, path = endpoint
    # A path parameter that is not in ids raises KeyError: add it to the fixture below.
    body: dict[str, Any] = {}
    if path.endswith("/search"):
        body = {"json": {"query": "x", "mode": "sparse"}}
    elif path.endswith("/chat"):
        body = {"json": {"question": "x", "model_id": "fake"}}
    elif method == "POST":
        body = {"files": {"file": ("a.pdf", text_pdf("new"), "application/pdf")}}
    response = client.request(method, path.format(**ids), headers=headers, **body)
    is_json = "json" in response.headers.get("content-type", "") and response.content
    return response.status_code, response.json() if is_json else None


@pytest.fixture
def owner(make_user: Callable[[], User]) -> User:
    return make_user()


@pytest.fixture
def ids(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    db: Session,
    owner: User,
    make_workspace: Callable[[User], Workspace],
    storage: FilesystemStorage,
    dispatched: list[UUID],
) -> dict[str, UUID | str]:
    workspace = make_workspace(owner)
    document = build_document(workspace)
    document.status = "failed"  # so that the owner may start it again
    storage.put(document.storage_key, BytesIO(text_pdf("secret")))
    db.add(document)
    db.flush()
    job = JobRepository(db).add(document_id=document.id, config_hash="c" * 64)
    job.status = "failed"
    db.flush()
    conversation = ChatRepository(db).add_conversation(
        workspace_id=workspace.id, user_id=owner.id, title="x", document_ids=None
    )
    # The chat of the owner works without a model server or an inference server.
    fake = ModelConfig(id="fake", label="Fake", provider="fake", model="fake")
    monkeypatch.setattr(get_settings(), "llm_models", [fake])
    app.dependency_overrides[get_embedder] = Embedder
    app.dependency_overrides[get_session_opener] = lambda: lambda: nullcontext(db)
    return {
        "workspace_id": workspace.id,
        "document_id": document.id,
        "job_id": job.id,
        "model_id": "fake",
        "conversation_id": conversation.id,
    }


def test_every_private_endpoint_needs_a_token(
    app: FastAPI, client: TestClient, ids: dict[str, UUID | str]
) -> None:
    private = [endpoint for endpoint in endpoints(app) if endpoint[1] not in PUBLIC]

    answers = {endpoint: call(client, endpoint, ids, {})[0] for endpoint in private}

    assert answers == dict.fromkeys(private, 401)


def test_foreign_ids_look_like_missing_ids_on_every_endpoint(
    app: FastAPI,
    client: TestClient,
    ids: dict[str, UUID | str],
    owner: User,
    make_user: Callable[[], User],
    make_workspace: Callable[[User], Workspace],
) -> None:
    stranger = make_user()
    make_workspace(stranger)
    with_id = [
        endpoint for endpoint in endpoints(app) if "{" in endpoint[1] and endpoint[1] not in SHARED
    ]
    assert len(with_id) >= 8  # the list must not become empty unnoticed

    for endpoint in with_id:
        foreign = call(client, endpoint, ids, auth_header(stranger))
        missing = call(client, endpoint, {name: uuid4() for name in ids}, auth_header(stranger))
        assert foreign[0] == 404, endpoint
        assert foreign == missing, endpoint

    # The same requests work for the owner, so the 404s above come from the access check.
    with_id.sort(key=lambda endpoint: endpoint[0] == "DELETE")
    for endpoint in with_id:
        assert call(client, endpoint, ids, auth_header(owner))[0] < 300, endpoint
