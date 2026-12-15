from collections.abc import Callable
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.cli import seed_dev_data
from app.config import get_settings
from app.core.security import create_access_token
from app.db.models import User, Workspace
from app.db.repositories.documents import DocumentRepository
from tests.integration.conftest import auth_header, build_document

pytestmark = pytest.mark.integration

MakeUser = Callable[[], User]
MakeWorkspace = Callable[[User], Workspace]


def test_me_lists_only_own_workspaces(
    client: TestClient, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    alice, bob = make_user(), make_user()
    own = make_workspace(alice)
    make_workspace(bob)

    response = client.get("/api/v1/me", headers=auth_header(alice))

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == alice.email
    assert body["workspaces"] == [{"id": str(own.id), "name": "Test", "role": "owner"}]


def test_me_tells_whether_reranking_is_available(
    client: TestClient, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = auth_header(make_user())
    monkeypatch.setattr(get_settings(), "reranker_model", "")
    assert client.get("/api/v1/me", headers=headers).json()["reranking_available"] is False

    monkeypatch.setattr(get_settings(), "reranker_model", "fake")
    assert client.get("/api/v1/me", headers=headers).json()["reranking_available"] is True


def test_requests_without_a_valid_token_are_rejected(
    client: TestClient, make_user: MakeUser
) -> None:
    secret = get_settings().jwt_secret.get_secret_value()
    expired = create_access_token(make_user().id, secret=secret, ttl=timedelta(seconds=-1))
    unknown_user = create_access_token(uuid4(), secret=secret, ttl=timedelta(minutes=5))

    for headers in (
        {},
        {"Authorization": "Bearer nonsense"},
        {"Authorization": f"Bearer {expired}"},
        {"Authorization": f"Bearer {unknown_user}"},
    ):
        response = client.get("/api/v1/me", headers=headers)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"


def test_document_is_only_found_for_members(
    db: Session, make_user: MakeUser, make_workspace: MakeWorkspace
) -> None:
    alice, bob = make_user(), make_user()
    document = build_document(make_workspace(alice))
    make_workspace(bob)
    db.add(document)
    db.flush()
    documents = DocumentRepository(db)

    assert documents.get_for_user(document_id=document.id, user_id=alice.id) is document
    assert documents.get_for_user(document_id=document.id, user_id=bob.id) is None


def test_seed_dev_can_run_twice(db: Session) -> None:
    first = seed_dev_data(db)
    second = seed_dev_data(db)

    assert [row.id for row in first] == [row.id for row in second]
