"""Questions and answers kept as conversations.

Each question is answered on its own, with the same pipeline that the evaluation measures:
the model does not see the earlier questions of the conversation (ADR 14).
"""

from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import anyio
import structlog
from sqlalchemy.orm import Session

from app.core.exceptions import ConversationNotFoundError
from app.db.models import ChatMessage, Conversation
from app.db.repositories.chat import ChatRepository
from app.modules.answering.citations import Citation
from app.modules.answering.context import Source
from app.modules.answering.service import Answer, AnswerService
from app.modules.answering.stream import VisibleText
from app.modules.providers.llm.base import (
    ContextTooLongError,
    GenerationResult,
    InvalidRequestError,
    ProviderError,
    ProviderUnavailableError,
    RateLimitedError,
)

log = structlog.get_logger()

TITLE_CHARS = 100

# Code and message for the user. The provider's own message may contain the prompt, so it is
# only logged by type.
PROVIDER_ERRORS: dict[type[ProviderError], tuple[str, str]] = {
    RateLimitedError: ("rate_limited", "The model provider is busy. Try again in a minute."),
    ProviderUnavailableError: (
        "model_unavailable",
        "The model cannot be reached right now. Try again in a minute.",
    ),
    ContextTooLongError: (
        "context_too_long",
        "The question and its sources are too long for this model.",
    ),
    InvalidRequestError: (
        "model_rejected_request",
        "The model provider refused the request. The model settings may be wrong.",
    ),
}
UNEXPECTED = ("answer_failed", "Something went wrong while answering.")

OpenSession = Callable[[], AbstractContextManager[Session]]


@dataclass(frozen=True)
class Turn:
    """A saved question and the sources found for it. The model has not been asked yet."""

    conversation: Conversation
    question: ChatMessage
    sources: list[Source]


@dataclass(frozen=True)
class SourcesFound:
    turn: Turn


@dataclass(frozen=True)
class TextDelta:
    text: str  # without the quote lines; the checked answer replaces it at the end


@dataclass(frozen=True)
class AnswerChecked:
    answer: Answer


@dataclass(frozen=True)
class AnswerSaved:
    message: ChatMessage


@dataclass(frozen=True)
class AnswerFailed:
    code: str
    detail: str
    retryable: bool
    message: ChatMessage  # saved as failed, so the conversation shows what happened


ChatEvent = SourcesFound | TextDelta | AnswerChecked | AnswerSaved | AnswerFailed


class ChatService:
    def __init__(self, *, session: Session, answers: AnswerService, open_session: OpenSession):
        """session serves start. Answers are saved with sessions from open_session, because
        the stream outlives the request's own session."""
        self._session = session
        self._answers = answers
        self._open_session = open_session

    def start(
        self,
        *,
        workspace_id: UUID,
        user_id: UUID,
        question: str,
        conversation_id: UUID | None = None,
        document_ids: list[UUID] | None = None,
    ) -> Turn:
        """Searches, then saves the question. Nothing is saved if the search fails.

        The caller checks that the user is a member of the workspace.
        """
        chats = ChatRepository(self._session)
        conversation = None
        if conversation_id is not None:
            conversation = chats.get_for_user(conversation_id, user_id=user_id)
            if conversation is None or conversation.workspace_id != workspace_id:
                raise ConversationNotFoundError
            document_ids = conversation.document_ids
        sources = self._answers.find_sources(
            workspace_id=workspace_id, question=question, document_ids=document_ids
        )
        if conversation is None:
            conversation = chats.add_conversation(
                workspace_id=workspace_id,
                user_id=user_id,
                title=title_of(question),
                document_ids=document_ids,
            )
        message = chats.add_message(
            ChatMessage(conversation_id=conversation.id, role="user", content=question)
        )
        self._session.commit()
        return Turn(conversation=conversation, question=message, sources=sources)

    async def reply(self, turn: Turn) -> AsyncGenerator[ChatEvent]:
        """The answer as events. It is saved in every case: complete, failed or stopped."""
        yield SourcesFound(turn)
        if not turn.sources:
            answer = self._answers.nothing_found()
            message = await self._save(self._answer_message(turn, answer))
            yield AnswerChecked(answer)
            yield AnswerSaved(message)
            return

        visible = VisibleText()
        shown: list[str] = []
        result: GenerationResult | None = None
        try:
            async for event in self._answers.stream(turn.question.content, turn.sources):
                if event.result is not None:
                    result = event.result
                text = visible.feed(event.delta)
                if text:
                    shown.append(text)
                    yield TextDelta(text)
            text = visible.finish()
            if text:
                shown.append(text)
                yield TextDelta(text)
            if result is None:
                raise ProviderError("the stream ended without a result")
        except (anyio.get_cancelled_exc_class(), GeneratorExit):
            # The user left: keep what was written so far.
            await self._save(self._unfinished(turn, "stopped", "".join(shown), None))
            raise
        except ProviderError as exc:
            code, detail = PROVIDER_ERRORS.get(type(exc), UNEXPECTED)
            log.warning("answer_failed", code=code, error=type(exc).__name__, model=self._model)
            message = await self._save(self._unfinished(turn, "failed", "".join(shown), code))
            yield AnswerFailed(code, detail, exc.retryable, message)
            return
        except Exception:
            log.exception("answer_failed", code=UNEXPECTED[0], model=self._model)
            message = await self._save(
                self._unfinished(turn, "failed", "".join(shown), UNEXPECTED[0])
            )
            yield AnswerFailed(*UNEXPECTED, retryable=False, message=message)
            return

        answer = self._answers.finish(result, turn.sources)
        # Saved before it is sent: a user who leaves now still finds it in the conversation.
        message = await self._save(self._answer_message(turn, answer))
        yield AnswerChecked(answer)
        yield AnswerSaved(message)

    @property
    def _model(self) -> str:
        return self._answers.model.id

    def _answer_message(self, turn: Turn, answer: Answer) -> ChatMessage:
        return ChatMessage(
            conversation_id=turn.conversation.id,
            role="assistant",
            status="complete",
            content=answer.text,
            found=answer.found,
            citations=[citation_record(citation) for citation in answer.citations],
            sources=[source_record(source) for source in turn.sources],
            usage=usage_record(answer.generation) if answer.generation else None,
            model_id=answer.model_id,
            prompt_version=answer.prompt_version if answer.generation else None,
            prompt_sha256=answer.prompt_sha256 if answer.generation else None,
        )

    def _unfinished(self, turn: Turn, status: str, text: str, code: str | None) -> ChatMessage:
        return ChatMessage(
            conversation_id=turn.conversation.id,
            role="assistant",
            status=status,
            content=text.strip(),
            sources=[source_record(source) for source in turn.sources],
            model_id=self._model,
            prompt_version=self._answers.prompt.version,
            prompt_sha256=self._answers.prompt.sha256,
            error_code=code,
        )

    async def _save(self, message: ChatMessage) -> ChatMessage:
        # Shielded: a user who leaves while it is written must not cancel the write.
        with anyio.CancelScope(shield=True):
            saved = await anyio.to_thread.run_sync(self._write, message)
        return saved

    def _write(self, message: ChatMessage) -> ChatMessage:
        with self._open_session() as session:
            ChatRepository(session).add_message(message)
            session.commit()
            return message


def title_of(question: str) -> str:
    line = " ".join(question.split())
    if len(line) <= TITLE_CHARS:
        return line
    return line[: TITLE_CHARS - 1].rsplit(" ", 1)[0] + "…"


def source_record(source: Source) -> dict[str, Any]:
    return {
        "label": source.label,
        "chunk_id": str(source.chunk_id),
        "document_id": str(source.document_id),
        "filename": source.filename,
        "page_start": source.page_start,
        "page_end": source.page_end,
        "image_pages": sorted(source.page_images),
    }


def citation_record(citation: Citation) -> dict[str, Any]:
    source = citation.source
    return {
        "label": citation.label,
        "quote": citation.quote,
        "verified": citation.verified,
        "weak": citation.weak,
        "found_in": citation.found_in,
        "problem": citation.problem,
        "page": citation.page,
        "document_id": str(source.document_id) if source else None,
        "chunk_id": str(source.chunk_id) if source else None,
        "filename": source.filename if source else None,
    }


def usage_record(generation: GenerationResult) -> dict[str, Any]:
    return {
        "served_model": generation.served_model,
        "finish_reason": generation.finish_reason,
        "input_tokens": generation.input_tokens,
        "output_tokens": generation.output_tokens,
        "latency_ms": round(generation.latency_ms, 1),
        "time_to_first_token_ms": (
            round(generation.time_to_first_token_ms, 1)
            if generation.time_to_first_token_ms is not None
            else None
        ),
    }
