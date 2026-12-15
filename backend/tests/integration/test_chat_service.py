"""What is saved when the user leaves in the middle of an answer."""

from collections.abc import AsyncIterator, Callable
from contextlib import nullcontext

import anyio
import pytest
from sqlalchemy.orm import Session

from app.db.models import ChatMessage, User, Workspace
from app.db.repositories.chat import ChatRepository
from app.db.repositories.documents import DocumentRepository
from app.modules.answering.service import AnswerService
from app.modules.chat.service import ChatService, TextDelta, title_of
from app.modules.documents.config import config_hash
from app.modules.providers.llm.base import GenerationRequest, StreamEvent
from app.modules.providers.llm.config import ModelConfig
from app.modules.providers.llm.fake import FakeLLMProvider
from app.modules.retrieval.service import RetrievalService
from tests.integration.test_evaluation import MEANING, Embedder, add_document

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

MODEL = ModelConfig(id="fake", label="Fake", provider="fake", model="fake")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class SlowProvider(FakeLLMProvider):
    """Waits between words, as a real model does, so there is time to leave."""

    async def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]:
        async for event in super().stream(request):
            await anyio.sleep(0.01)
            yield event


@pytest.fixture
def chat(
    db: Session, make_user: Callable[[], User], make_workspace: Callable[[User], Workspace]
) -> tuple[ChatService, Workspace, User]:
    user = make_user()
    workspace = make_workspace(user)
    add_document(db, workspace, [("Kurul dokuz üyeden oluşur.", MEANING)])
    provider = SlowProvider(lambda _: 'Kurul dokuz üyeden oluşur [S1].\n---\n[S1] "dokuz"')
    answers = AnswerService(
        retrieval=RetrievalService(session=db, embedder=Embedder(), config_hash=config_hash()),
        documents=DocumentRepository(db),
        provider=provider,
        model=MODEL,
    )
    service = ChatService(session=db, answers=answers, open_session=lambda: nullcontext(db))
    return service, workspace, user


def answers_of(db: Session, conversation_id: object) -> list[ChatMessage]:
    return [m for m in ChatRepository(db).messages(conversation_id) if m.role == "assistant"]  # type: ignore[arg-type]


async def test_a_cancelled_answer_is_saved_as_stopped(
    db: Session, chat: tuple[ChatService, Workspace, User]
) -> None:
    service, workspace, user = chat
    turn = service.start(workspace_id=workspace.id, user_id=user.id, question="Kurul kaç üye?")

    with anyio.CancelScope() as scope:
        async for event in service.reply(turn):
            if isinstance(event, TextDelta):
                scope.cancel()  # the connection closed

    (answer,) = answers_of(db, turn.conversation.id)
    assert (answer.status, answer.content) == ("stopped", "Kurul")
    assert answer.sources[0]["label"] == "S1"


async def test_a_closed_stream_is_saved_as_stopped(
    db: Session, chat: tuple[ChatService, Workspace, User]
) -> None:
    service, workspace, user = chat
    turn = service.start(workspace_id=workspace.id, user_id=user.id, question="Kurul kaç üye?")

    events = service.reply(turn)
    async for event in events:
        if isinstance(event, TextDelta) and "dokuz" in event.text:
            break
    await events.aclose()  # what happens to a stream that nobody reads any more

    (answer,) = answers_of(db, turn.conversation.id)
    assert (answer.status, answer.content) == ("stopped", "Kurul dokuz")


def test_a_long_question_gets_a_short_title() -> None:
    question = "Bu kanuna göre veri sorumlusunun yükümlülükleri nelerdir ve " * 4

    title = title_of(question)

    assert len(title) <= 100
    assert title.endswith("…") and not title.endswith(" …")
    assert title_of("  Kurul \n kaç üye?  ") == "Kurul kaç üye?"
