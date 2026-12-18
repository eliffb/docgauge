from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.sse import EventSourceResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.api.deps import CurrentMembership, CurrentUser, DbSession
from app.api.pagination import decode_cursor, encode_cursor
from app.api.v1.models import find_model
from app.api.v1.search import get_embedder
from app.core.exceptions import (
    ConversationNotFoundError,
    ModelCannotSeeError,
    ModelUnavailableError,
)
from app.core.text import clean_text
from app.db.repositories.chat import ChatRepository
from app.db.repositories.documents import DocumentRepository
from app.db.session import get_session_factory
from app.modules.answering.citations import Problem
from app.modules.answering.pages import PageImages
from app.modules.answering.service import AnswerService
from app.modules.chat.service import (
    AnswerChecked,
    AnswerFailed,
    AnswerSaved,
    ChatEvent,
    ChatService,
    OpenSession,
    SourcesFound,
    TextDelta,
    Turn,
    citation_record,
)
from app.modules.documents.config import config_hash
from app.modules.providers.inference import Embedder
from app.modules.providers.llm.base import FinishReason, LLMProvider
from app.modules.providers.llm.config import MissingApiKeyError, ModelConfig, build_provider
from app.modules.retrieval.service import RetrievalService
from app.storage import Storage, get_storage

router = APIRouter(tags=["chat"])


class ChatRequest(BaseModel):
    question: Annotated[
        str,
        Field(max_length=2000),
        AfterValidator(lambda text: clean_text(text).strip()),
        Field(min_length=1),
    ]
    # Chosen by the user each time: a hosted model sends the sources to another company.
    model_id: str
    # Missing: a new conversation starts.
    conversation_id: UUID | None = None
    # Only when a conversation starts; later questions search the same documents.
    # Missing: all documents of the workspace. Unknown ids are ignored.
    document_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)] | None = None
    # pages: the model also gets images of the found pages. Only for models with vision.
    mode: Literal["text", "pages"] = "text"

    @model_validator(mode="after")
    def _documents_only_at_the_start(self) -> "ChatRequest":
        if self.conversation_id is not None and self.document_ids is not None:
            raise ValueError("document_ids can only be given when a conversation starts")
        return self


class SourceOut(BaseModel):
    label: str
    chunk_id: UUID
    document_id: UUID
    filename: str
    page_start: int
    page_end: int
    # Pages that the model got as images (multimodal mode). Empty for text only.
    image_pages: list[int] = []


class CitationOut(BaseModel):
    label: str
    quote: str | None
    # The quote is really in the source. It does not prove that it supports the answer.
    verified: bool
    # Verified, but only a few words, often a heading: it hardly supports the statement.
    # False for answers saved before this was checked.
    weak: bool = False
    # The quote is not in the source the model named but in this other given source, which
    # document_id and page then describe. Models mix up the numbers of sources.
    found_in: str | None = None
    problem: Problem | None
    page: int | None
    document_id: UUID | None  # None: the model named a source that it was not given
    chunk_id: UUID | None
    filename: str | None


class Usage(BaseModel):
    served_model: str
    finish_reason: FinishReason
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: float
    time_to_first_token_ms: float | None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    role: Literal["user", "assistant"]
    # failed: the model could not answer. stopped: the user left before the answer was done.
    status: Literal["complete", "failed", "stopped"]
    content: str  # an answer has [S1] markers; empty when the documents do not answer it
    found: bool | None  # answers only
    citations: list[CitationOut]
    sources: list[SourceOut]
    usage: Usage | None
    model_id: str | None
    prompt_version: str | None
    error_code: str | None
    created_at: datetime


class ConversationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    title: str
    document_ids: list[UUID] | None
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationSummary):
    messages: list[MessageOut]


class ConversationList(BaseModel):
    items: list[ConversationSummary]
    next_cursor: str | None


# Events of POST /chat, in this order: retrieval, token (any number), citations, done.
# error replaces citations and done when the model fails.


class RetrievalEvent(BaseModel):
    type: Literal["retrieval"] = "retrieval"
    conversation: ConversationSummary
    question: MessageOut
    sources: list[SourceOut]  # what the model reads, as S1, S2, ...


class TokenEvent(BaseModel):
    type: Literal["token"] = "token"
    # A piece of the answer. Quote lines are left out; citations brings the final text.
    text: str


class CitationsEvent(BaseModel):
    type: Literal["citations"] = "citations"
    text: str  # the whole answer, to replace the pieces
    found: bool
    truncated: bool
    citations: list[CitationOut]


class DoneEvent(BaseModel):
    type: Literal["done"] = "done"
    message: MessageOut


class ErrorEvent(BaseModel):
    type: Literal["error"] = "error"
    code: str
    detail: str
    retryable: bool
    message: MessageOut  # the failed answer as saved


ChatStreamEvent = Annotated[
    RetrievalEvent | TokenEvent | CitationsEvent | DoneEvent | ErrorEvent,
    Field(discriminator="type"),
]

ProviderFactory = Callable[[ModelConfig], LLMProvider]


def get_provider_factory() -> ProviderFactory:
    return build_provider


def get_session_opener() -> OpenSession:
    return get_session_factory()


@dataclass(frozen=True)
class StartedChat:
    service: ChatService
    turn: Turn


def start_chat(
    membership: CurrentMembership,
    body: ChatRequest,
    db: DbSession,
    embedder: Annotated[Embedder, Depends(get_embedder)],
    providers: Annotated[ProviderFactory, Depends(get_provider_factory)],
    open_session: Annotated[OpenSession, Depends(get_session_opener)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> StartedChat:
    """Everything that can fail with an HTTP status, before the stream begins."""
    model = find_model(body.model_id)
    if body.mode == "pages" and not model.vision:
        raise ModelCannotSeeError
    try:
        provider = providers(model)
    except MissingApiKeyError:
        raise ModelUnavailableError from None
    documents = DocumentRepository(db)
    answers = AnswerService(
        retrieval=RetrievalService(session=db, embedder=embedder, config_hash=config_hash()),
        documents=documents,
        provider=provider,
        model=model,
        pages=PageImages(storage=storage, documents=documents) if body.mode == "pages" else None,
    )
    service = ChatService(session=db, answers=answers, open_session=open_session)
    turn = service.start(
        workspace_id=membership.workspace_id,
        user_id=membership.user_id,
        question=body.question,
        conversation_id=body.conversation_id,
        document_ids=body.document_ids,
    )
    return StartedChat(service=service, turn=turn)


# POST, because questions are private and URLs end up in logs.
@router.post("/workspaces/{workspace_id}/chat", response_class=EventSourceResponse)
async def chat(
    started: Annotated[StartedChat, Depends(start_chat)],
) -> AsyncIterator[ChatStreamEvent]:
    """Answer a question from the documents, as Server-Sent Events.

    The question is saved and the documents are searched before the stream starts, so those
    errors come as normal HTTP errors. Each question is answered on its own: the model does
    not see the earlier questions of the conversation.
    """
    async for event in started.service.reply(started.turn):
        yield to_api(event)


def to_api(
    event: ChatEvent,
) -> RetrievalEvent | TokenEvent | CitationsEvent | DoneEvent | ErrorEvent:
    match event:
        case SourcesFound(turn):
            return RetrievalEvent(
                conversation=ConversationSummary.model_validate(turn.conversation),
                question=MessageOut.model_validate(turn.question),
                sources=[
                    SourceOut.model_validate(source, from_attributes=True)
                    for source in turn.sources
                ],
            )
        case TextDelta(text):
            return TokenEvent(text=text)
        case AnswerChecked(answer):
            return CitationsEvent(
                text=answer.text,
                found=answer.found,
                truncated=answer.truncated,
                citations=[
                    CitationOut.model_validate(citation_record(citation))
                    for citation in answer.citations
                ],
            )
        case AnswerSaved(message):
            return DoneEvent(message=MessageOut.model_validate(message))
        case AnswerFailed(code, detail, retryable, message):
            return ErrorEvent(
                code=code,
                detail=detail,
                retryable=retryable,
                message=MessageOut.model_validate(message),
            )


@router.get("/workspaces/{workspace_id}/conversations")
def list_conversations(
    membership: CurrentMembership,
    db: DbSession,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ConversationList:
    """The user's own conversations in the workspace, newest first."""
    rows = ChatRepository(db).list_page(
        workspace_id=membership.workspace_id,
        user_id=membership.user_id,
        after=decode_cursor(cursor) if cursor else None,
        limit=limit + 1,  # one extra row tells us whether another page exists
    )
    items = rows[:limit]
    return ConversationList(
        items=[ConversationSummary.model_validate(row) for row in items],
        next_cursor=encode_cursor(items[-1].created_at, items[-1].id)
        if len(rows) > limit
        else None,
    )


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: UUID, user: CurrentUser, db: DbSession) -> ConversationDetail:
    """With all its messages, oldest first."""
    chats = ChatRepository(db)
    conversation = chats.get_for_user(conversation_id, user_id=user.id)
    if conversation is None:
        raise ConversationNotFoundError
    return ConversationDetail(
        **ConversationSummary.model_validate(conversation).model_dump(),
        messages=[
            MessageOut.model_validate(message) for message in chats.messages(conversation.id)
        ],
    )


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: UUID, user: CurrentUser, db: DbSession) -> Response:
    chats = ChatRepository(db)
    conversation = chats.get_for_user(conversation_id, user_id=user.id)
    if conversation is None:
        raise ConversationNotFoundError
    chats.delete(conversation)
    db.commit()
    return Response(status_code=204)
