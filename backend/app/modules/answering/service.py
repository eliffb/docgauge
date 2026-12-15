from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, replace
from uuid import UUID

import structlog

from app.db.repositories.documents import DocumentRepository
from app.modules.answering.citations import Citation, parse_answer
from app.modules.answering.context import Source, format_sources, number_sources
from app.modules.answering.prompts import Prompt, load_prompt
from app.modules.providers.llm.base import (
    GenerationResult,
    LLMProvider,
    Message,
    StreamEvent,
)
from app.modules.providers.llm.config import ModelConfig
from app.modules.retrieval.service import RetrievalService

log = structlog.get_logger()

# Hybrid search had a page with the answer among the first five for 31 of 32 questions (ADR 11).
SOURCES = 5


@dataclass(frozen=True)
class Answer:
    text: str  # with [S1] markers; empty when not found
    found: bool  # False: the documents do not answer the question, as far as the model saw
    truncated: bool  # cut off at the output limit, so possibly incomplete
    citations: list[Citation]
    sources: list[Source]  # all that the model was given, cited or not
    prompt_version: str
    prompt_sha256: str
    model_id: str
    generation: GenerationResult | None  # None: nothing was found, the model was not asked


class AnswerService:
    def __init__(
        self,
        *,
        retrieval: RetrievalService,
        documents: DocumentRepository,
        provider: LLMProvider,
        model: ModelConfig,
        prompt: Prompt | None = None,
        sources: int = SOURCES,
        rerank: bool = False,
    ) -> None:
        self._retrieval = retrieval
        self._documents = documents
        self._provider = provider
        self._model = model
        self._prompt = prompt or load_prompt()
        self._limit = sources
        self._rerank = rerank

    def find_sources(
        self, *, workspace_id: UUID, question: str, document_ids: Sequence[UUID] | None = None
    ) -> list[Source]:
        """Reads the database. The caller checks that the user is a member of the workspace."""
        result = self._retrieval.search(
            workspace_id=workspace_id,
            query=question,
            document_ids=document_ids,
            rerank=self._rerank,
            limit=self._limit,
        )
        sources = number_sources([hit.chunk for hit in result.hits])
        return [self._with_page_texts(source) for source in sources]

    def messages(self, question: str, sources: list[Source]) -> list[Message]:
        system, user = self._prompt.render(sources=format_sources(sources), question=question)
        return [Message.text("system", system), Message.text("user", user)]

    async def generate(self, question: str, sources: list[Source]) -> Answer:
        if not sources:
            return self.nothing_found()
        request = self._model.request(self.messages(question, sources))
        generation = await self._provider.generate(request)
        return self.finish(generation, sources)

    def stream(self, question: str, sources: list[Source]) -> AsyncIterator[StreamEvent]:
        """The model's output piece by piece. Pass the last event's result to finish.

        Call only with sources: without them, nothing_found is the answer.
        """
        return self._provider.stream(self._model.request(self.messages(question, sources)))

    def nothing_found(self) -> Answer:
        # Nothing to read: asking the model would only invite an answer from its memory.
        return self._answer("", found=False, sources=[], generation=None)

    @property
    def model(self) -> ModelConfig:
        return self._model

    @property
    def prompt(self) -> Prompt:
        return self._prompt

    def finish(self, generation: GenerationResult, sources: list[Source]) -> Answer:
        """The answer from the model's whole output. Also for a streamed one."""
        parsed = parse_answer(generation.content, sources)
        answer = self._answer(
            parsed.text,
            found=parsed.found,
            sources=sources,
            generation=generation,
            citations=parsed.citations,
        )
        # Without the question or the answer: logs must not contain document content.
        log.info(
            "answer_finished",
            model=self._model.id,
            prompt=self._prompt.version,
            found=answer.found,
            sources=len(sources),
            citations=len(answer.citations),
            verified=sum(citation.verified for citation in answer.citations),
            finish_reason=generation.finish_reason,
            latency_ms=round(generation.latency_ms),
        )
        return answer

    def _answer(
        self,
        text: str,
        *,
        found: bool,
        sources: list[Source],
        generation: GenerationResult | None,
        citations: list[Citation] | None = None,
    ) -> Answer:
        return Answer(
            text=text,
            found=found,
            truncated=generation is not None and generation.finish_reason == "length",
            citations=citations or [],
            sources=sources,
            prompt_version=self._prompt.version,
            prompt_sha256=self._prompt.sha256,
            model_id=self._model.id,
            generation=generation,
        )

    def _with_page_texts(self, source: Source) -> Source:
        if source.page_start == source.page_end:
            return source
        pages = self._documents.list_pages(
            source.document_id,
            from_page=source.page_start,
            limit=source.page_end - source.page_start + 1,
        )
        return replace(source, page_texts={page.page_number: page.extracted_text for page in pages})
