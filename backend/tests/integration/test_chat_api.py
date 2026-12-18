import io
import json
from collections.abc import AsyncIterator, Callable
from contextlib import nullcontext
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.chat import get_provider_factory, get_session_opener
from app.api.v1.search import get_embedder
from app.config import get_settings
from app.db.models import ChatMessage, Document, User, Workspace, WorkspaceMember
from app.modules.providers.llm.base import (
    GenerationRequest,
    ImagePart,
    LLMProvider,
    ProviderUnavailableError,
    StreamEvent,
)
from app.modules.providers.llm.config import ModelConfig, build_provider
from app.modules.providers.llm.fake import FakeLLMProvider
from app.storage import get_storage
from app.storage.filesystem import FilesystemStorage
from tests.integration.conftest import auth_header
from tests.integration.test_evaluation import MEANING, OTHER, Embedder, add_document
from tests.pdfs import text_pdf

pytestmark = pytest.mark.integration

FAKE = ModelConfig(id="fake", label="Fake", provider="fake", model="fake")
SEEING = ModelConfig(id="seeing", label="Seeing", provider="fake", model="fake", vision=True)
CLAUDE = ModelConfig(
    id="claude",
    label="Claude",
    provider="anthropic",
    model="claude-opus-5-5",
    api_key_env="DOCGAUGE_TEST_NO_SUCH_KEY",
)
ANSWER = 'Kurul dokuz üyedir [S1].\n---\n[S1] "dokuz üyeden oluşur"'


class FailingProvider(FakeLLMProvider):
    """Fails after the first word if the test says so."""

    def __init__(self, answer: Callable[[GenerationRequest], str], *, setup: "Setup") -> None:
        super().__init__(answer)
        self._setup = setup

    async def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]:
        async for event in super().stream(request):
            yield event
            if self._setup.fail is not None:
                raise self._setup.fail


class Setup:
    def __init__(self, client: TestClient, user: User, workspace: Workspace) -> None:
        self.client = client
        self.user = user
        self.workspace = workspace
        self.answer: Callable[[GenerationRequest], str] = lambda _: ANSWER
        self.fail: Exception | None = None
        self.requests: list[GenerationRequest] = []

    def provider(self, config: ModelConfig) -> LLMProvider:
        if config.provider != "fake":
            return build_provider(config)
        provider = FailingProvider(lambda request: self.answer(request), setup=self)
        provider.requests = self.requests
        return provider

    def ask(self, question: str, **fields: Any) -> tuple[int, list[dict[str, Any]]]:
        response = self.client.post(
            f"/api/v1/workspaces/{self.workspace.id}/chat",
            json={"question": question, "model_id": "fake", **fields},
            headers=auth_header(self.user),
        )
        if response.headers["content-type"].startswith("text/event-stream"):
            return response.status_code, events(response.text)
        return response.status_code, [response.json()]


def events(body: str) -> list[dict[str, Any]]:
    result = []
    for block in body.split("\n\n"):
        data = [line[len("data: ") :] for line in block.splitlines() if line.startswith("data: ")]
        if data:
            result.append(json.loads("\n".join(data)))
    return result


@pytest.fixture
def setup(
    app: FastAPI,
    client: TestClient,
    db: Session,
    make_user: Callable[[], User],
    make_workspace: Callable[[User], Workspace],
    monkeypatch: pytest.MonkeyPatch,
) -> Setup:
    monkeypatch.setattr(get_settings(), "llm_models", [FAKE, SEEING, CLAUDE])
    user = make_user()
    result = Setup(client, user, make_workspace(user))
    app.dependency_overrides[get_embedder] = Embedder
    app.dependency_overrides[get_provider_factory] = lambda: result.provider
    app.dependency_overrides[get_session_opener] = lambda: lambda: nullcontext(db)
    return result


def add_kurul(db: Session, workspace: Workspace) -> UUID:
    return add_document(
        db,
        workspace,
        [
            ("Kanunun amacı kişisel verileri korumaktır.", OTHER),
            ("Kurul dokuz üyeden oluşur.", MEANING),
        ],
    )


def test_an_answer_streams_with_checked_sources(setup: Setup, db: Session) -> None:
    document_id = add_kurul(db, setup.workspace)

    status, stream = setup.ask("Kurul kaç üyeden oluşur?")

    assert status == 200
    kinds = [event["type"] for event in stream]
    assert kinds[0] == "retrieval" and kinds[-2:] == ["citations", "done"]
    assert set(kinds[1:-2]) == {"token"}
    retrieval, citations, done = stream[0], stream[-2], stream[-1]
    assert retrieval["question"]["content"] == "Kurul kaç üyeden oluşur?"
    assert retrieval["conversation"]["title"] == "Kurul kaç üyeden oluşur?"
    assert [(s["label"], s["page_start"]) for s in retrieval["sources"]] == [("S1", 2), ("S2", 1)]
    # The quote lines never reach the screen.
    assert "".join(event["text"] for event in stream[1:-2]).strip() == "Kurul dokuz üyedir [S1]."
    assert citations["text"] == "Kurul dokuz üyedir [S1]."
    (citation,) = citations["citations"]
    assert citation["verified"] and citation["page"] == 2
    assert citation["document_id"] == str(document_id)
    message = done["message"]
    assert (message["role"], message["status"], message["found"]) == ("assistant", "complete", True)
    assert message["usage"]["finish_reason"] == "stop"
    assert message["prompt_version"] == "answer-v2"

    detail = setup.client.get(
        f"/api/v1/conversations/{retrieval['conversation']['id']}", headers=auth_header(setup.user)
    ).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["messages"][1] == message


def test_a_follow_up_question_joins_the_conversation(setup: Setup, db: Session) -> None:
    add_kurul(db, setup.workspace)
    _, first = setup.ask("Kurul kaç üyeden oluşur?")
    conversation_id = first[0]["conversation"]["id"]

    status, second = setup.ask("Kanunun amacı ne?", conversation_id=conversation_id)

    assert status == 200 and second[-1]["type"] == "done"
    assert second[0]["conversation"]["id"] == conversation_id
    detail = setup.client.get(
        f"/api/v1/conversations/{conversation_id}", headers=auth_header(setup.user)
    ).json()
    assert [m["content"][:5] for m in detail["messages"]] == ["Kurul", "Kurul", "Kanun", "Kurul"]
    # Each question on its own: the model saw only the last question.
    assert "Kurul kaç" not in setup.requests[-1].messages[-1].parts[0].text  # type: ignore[union-attr]


def test_without_documents_the_answer_is_not_found_and_the_model_is_not_asked(
    setup: Setup,
) -> None:
    status, stream = setup.ask("Kurul kaç üyeden oluşur?")

    assert status == 200
    assert [event["type"] for event in stream] == ["retrieval", "citations", "done"]
    assert stream[1]["found"] is False
    assert stream[2]["message"]["usage"] is None
    assert setup.requests == []


def test_not_found_is_not_streamed(setup: Setup, db: Session) -> None:
    add_kurul(db, setup.workspace)
    setup.answer = lambda _: "NOT_FOUND"

    _, stream = setup.ask("Kurulun başkanı kim?")

    assert [event["type"] for event in stream] == ["retrieval", "citations", "done"]
    assert (stream[1]["found"], stream[2]["message"]["content"]) == (False, "")


def test_a_failing_model_ends_the_stream_with_an_error_and_is_saved(
    setup: Setup, db: Session
) -> None:
    add_kurul(db, setup.workspace)
    setup.fail = ProviderUnavailableError("connection refused by 10.0.0.5")

    status, stream = setup.ask("Kurul kaç üyeden oluşur?")

    assert status == 200
    error = stream[-1]
    assert error["type"] == "error"
    assert (error["code"], error["retryable"]) == ("model_unavailable", True)
    assert "10.0.0.5" not in json.dumps(stream)  # the provider's own message stays in the logs
    assert error["message"]["status"] == "failed"
    assert error["message"]["error_code"] == "model_unavailable"
    assert error["message"]["content"] == "Kurul"  # what was shown before it failed
    saved = db.get(ChatMessage, UUID(error["message"]["id"]))
    assert saved is not None and saved.status == "failed"


def test_errors_before_the_stream_are_http_errors(setup: Setup, db: Session) -> None:
    add_kurul(db, setup.workspace)

    unknown_model = setup.ask("Soru?", model_id="nope")
    no_key = setup.ask("Soru?", model_id="claude")
    unknown_conversation = setup.ask("Soru?", conversation_id=str(uuid4()))
    both = setup.ask("Soru?", conversation_id=str(uuid4()), document_ids=[str(uuid4())])
    empty = setup.ask("   ")

    assert (unknown_model[0], unknown_model[1][0]["code"]) == (404, "model_not_found")
    assert (no_key[0], no_key[1][0]["code"]) == (503, "model_unavailable")
    assert (unknown_conversation[0], unknown_conversation[1][0]["code"]) == (
        404,
        "conversation_not_found",
    )
    assert both[0] == 422 and empty[0] == 422
    assert db.query(ChatMessage).count() == 0  # nothing was saved


def test_a_conversation_keeps_its_documents(setup: Setup, db: Session) -> None:
    add_kurul(db, setup.workspace)
    other = add_document(db, setup.workspace, [("Kurul yedi üyeden oluşur.", MEANING)])

    _, first = setup.ask("Kurul kaç üyeden oluşur?", document_ids=[str(other)])
    conversation = first[0]["conversation"]
    _, second = setup.ask("Kurul kaç üye?", conversation_id=conversation["id"])

    assert conversation["document_ids"] == [str(other)]
    for stream in (first, second):
        assert {source["document_id"] for source in stream[0]["sources"]} == {str(other)}


def test_conversations_are_listed_and_deleted(setup: Setup, db: Session) -> None:
    add_kurul(db, setup.workspace)
    for question in ("Birinci?", "İkinci?", "Üçüncü?"):
        setup.ask(question)
    headers = auth_header(setup.user)
    url = f"/api/v1/workspaces/{setup.workspace.id}/conversations"

    first = setup.client.get(url, params={"limit": 2}, headers=headers).json()
    rest = setup.client.get(
        url, params={"limit": 2, "cursor": first["next_cursor"]}, headers=headers
    ).json()

    assert [c["title"] for c in first["items"] + rest["items"]] == [
        "Üçüncü?",
        "İkinci?",
        "Birinci?",
    ]
    assert rest["next_cursor"] is None

    conversation_id = first["items"][0]["id"]
    deleted = setup.client.delete(f"/api/v1/conversations/{conversation_id}", headers=headers)
    assert deleted.status_code == 204
    gone = setup.client.get(f"/api/v1/conversations/{conversation_id}", headers=headers)
    assert gone.status_code == 404


def test_another_member_does_not_see_the_conversation(
    setup: Setup, db: Session, make_user: Callable[[], User]
) -> None:
    add_kurul(db, setup.workspace)
    _, stream = setup.ask("Kurul kaç üyeden oluşur?")
    conversation_id = stream[0]["conversation"]["id"]
    colleague = make_user()
    db.add(WorkspaceMember(workspace_id=setup.workspace.id, user_id=colleague.id))
    db.flush()
    headers = auth_header(colleague)

    listed = setup.client.get(
        f"/api/v1/workspaces/{setup.workspace.id}/conversations", headers=headers
    ).json()
    opened = setup.client.get(f"/api/v1/conversations/{conversation_id}", headers=headers)
    setup.user = colleague
    continued = setup.ask("Ya başkan?", conversation_id=conversation_id)

    assert listed["items"] == []
    assert opened.status_code == 404
    assert continued[0] == 404


def test_a_model_that_can_see_gets_the_pages(
    setup: Setup, db: Session, app: FastAPI, tmp_path: Path
) -> None:
    document_id = add_kurul(db, setup.workspace)
    storage = FilesystemStorage(tmp_path)
    document = db.get(Document, document_id)
    assert document is not None
    pdf = text_pdf("Kanunun amacı kişisel verileri korumaktır.", "Kurul dokuz üyeden oluşur.")
    storage.put(document.storage_key, io.BytesIO(pdf))
    app.dependency_overrides[get_storage] = lambda: storage

    status, stream = setup.ask("Kurul kaç üyeden oluşur?", model_id="seeing", mode="pages")

    assert status == 200
    message = stream[-1]["message"]
    assert message["prompt_version"] == "answer-pages-v1"
    assert [s["image_pages"] for s in message["sources"]] == [[2], [1]]
    assert message["citations"][0]["verified"]
    parts = setup.requests[0].messages[-1].parts
    images = [part for part in parts if isinstance(part, ImagePart)]
    assert len(images) == 2
    assert all(image.data.startswith(b"\xff\xd8") for image in images)  # JPEG
    assert parts.index(images[0]) < len(parts) - 1  # the images come before the question


def test_only_a_model_that_can_see_gets_the_pages(setup: Setup, db: Session) -> None:
    add_kurul(db, setup.workspace)

    status, (error,) = setup.ask("Kurul kaç üyeden oluşur?", mode="pages")
    _, stream = setup.ask("Kurul kaç üyeden oluşur?", model_id="seeing")

    assert status == 400
    assert error["code"] == "model_cannot_see"
    assert stream[-1]["message"]["sources"][0]["image_pages"] == []  # text mode: no images
    assert not any(isinstance(p, ImagePart) for p in setup.requests[0].messages[-1].parts)
