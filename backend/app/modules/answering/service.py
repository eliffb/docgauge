from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, replace
from uuid import UUID, uuid5

import structlog

from app.db.repositories.documents import DocumentRepository
from app.modules.answering.citations import Citation, parse_answer
from app.modules.answering.context import Source, format_sources, number_sources
from app.modules.answering.pages import MIME_TYPE, PageImages
from app.modules.answering.prompts import Prompt, load_prompt
from app.modules.providers.llm.base import (
    GenerationResult,
    ImagePart,
    LLMProvider,
    Message,
    StreamEvent,
    TextPart,
)
from app.modules.providers.llm.config import ModelConfig
from app.modules.retrieval.service import RetrievalService

log = structlog.get_logger()

# Hybrid search had a page with the answer among the first five for 31 of 32 questions (ADR 11).
SOURCES = 5
# A cautious guess for the prompt size: Turkish needs more tokens per character than English.
CHARS_PER_TOKEN = 3
# Claude counts width * height / 750 tokens for an image, about 1600 for a page at 1280 pixels.
# Local vision models are in the same range.
IMAGE_TOKENS = 1600
# Multimodal mode has its own prompt: it says what the images are for.
PAGES_PROMPT = "answer-pages-v1"
# Problems that a second request may fix: the model only has to copy better.
REPAIRABLE = frozenset({"no_quote", "quote_too_short", "quote_not_found"})
REPAIR_REQUEST = (
    "These sources have no quote that could be found in them: {labels}. Write the whole answer "
    "again in the same form. For each source, copy a full sentence exactly as it is written in "
    "that source. If no sentence there supports the statement, remove the statement or its "
    "source."
)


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
    repaired: bool = False  # a second request was sent to fix the quotes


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
        pages: PageImages | None = None,
    ) -> None:
        """With pages, the model also gets images of the found pages (multimodal mode)."""
        self._retrieval = retrieval
        self._documents = documents
        self._provider = provider
        self._model = model
        self._pages = pages
        self._prompt = prompt or load_prompt(PAGES_PROMPT if pages else None)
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
        sources = self.fit(question, [self._with_page_texts(source) for source in sources])
        return self._pages.add_to(sources) if self._pages else sources

    def page_sources(self, question: str, pages: Sequence[tuple[UUID, int]]) -> list[Source]:
        """Whole pages as sources, in the given order, instead of what the search finds.

        For the oracle control of the evaluation: the model gets the pages with the answer, so
        a wrong answer is the model's fault, not the search's. Reads the database; the caller
        checks access.
        """
        sources = []
        for number, (document_id, page) in enumerate(pages, start=1):
            rows = self._documents.list_pages(document_id, from_page=page, limit=1)
            if not rows or rows[0].page_number != page:
                raise LookupError(f"document {document_id} has no page {page}")
            sources.append(
                Source(
                    label=f"S{number}",
                    # Not a chunk: an id that stays the same for the same page.
                    chunk_id=uuid5(document_id, f"page-{page}"),
                    document_id=document_id,
                    filename=self._documents.filename(document_id) or "",
                    page_start=page,
                    page_end=page,
                    text=rows[0].extracted_text,
                )
            )
        sources = self.fit(question, sources)
        return self._pages.add_to(sources) if self._pages else sources

    async def generate_closed_book(self, question: str) -> Answer:
        """The model's answer without any source: what it knows by heart.

        For the closed-book control of the evaluation, with a prompt made for it. A model that
        answers the questions of a dataset without the documents has seen their content in
        training, and a score with sources then measures its memory as well.
        """
        system, user = self._prompt.render(sources="", question=question)
        request = self._model.request([Message.text("system", system), Message.text("user", user)])
        return self.finish(await self._provider.generate(request), [])

    def fit(self, question: str, sources: list[Source]) -> list[Source]:
        """Leaves out the last sources while the prompt would not fit into the model's context.

        The last are the least relevant. One source always stays: without any, the model would
        not be asked at all.
        """
        limit = self._model.context_tokens
        if limit is None:
            return sources
        budget = limit - self._model.max_output_tokens
        kept = list(sources)
        while len(kept) > 1 and self._estimate(question, kept) > budget:
            kept.pop()
        if len(kept) < len(sources):
            log.warning(
                "sources_left_out_for_context",
                model=self._model.id,
                given=len(kept),
                found=len(sources),
                context_tokens=limit,
            )
        return kept

    def _estimate(self, question: str, sources: list[Source]) -> int:
        characters = sum(
            len(part.text)
            for message in self.messages(question, sources)
            for part in message.parts
            if isinstance(part, TextPart)
        )
        images = 0
        if self._pages:
            pages = {
                (s.document_id, p) for s in sources for p in range(s.page_start, s.page_end + 1)
            }
            images = min(len(pages), self._pages.max_images)
        return characters // CHARS_PER_TOKEN + images * IMAGE_TOKENS

    def messages(self, question: str, sources: list[Source]) -> list[Message]:
        system, user = self._prompt.render(sources=format_sources(sources), question=question)
        images: list[TextPart | ImagePart] = []
        for source in sources:
            for page, data in sorted(source.page_images.items()):
                images += [
                    TextPart(f"Image of {source.label}, {source.filename}, page {page}:"),
                    ImagePart(data, MIME_TYPE),
                ]
        if not images:
            return [Message.text("system", system), Message.text("user", user)]
        # Images first: models read a question about images better after the images.
        return [Message.text("system", system), Message("user", [*images, TextPart(user)])]

    async def generate(
        self, question: str, sources: list[Source], *, repair: bool = False
    ) -> Answer:
        """With repair, an answer with quotes that were not found is asked for once more."""
        if not sources:
            return self.nothing_found()
        request = self._model.request(self.messages(question, sources))
        generation = await self._provider.generate(request)
        answer = self.finish(generation, sources)
        if repair and needs_repair(answer):
            return await self._repair(question, sources, answer)
        return answer

    async def _repair(self, question: str, sources: list[Source], first: Answer) -> Answer:
        assert first.generation is not None  # noqa: S101 - needs_repair checked it
        labels = ", ".join(c.label for c in first.citations if c.problem in REPAIRABLE)
        messages = [
            *self.messages(question, sources),
            Message.text("assistant", first.generation.content),
            Message.text("user", REPAIR_REQUEST.format(labels=labels)),
        ]
        second = self.finish(await self._provider.generate(self._model.request(messages)), sources)
        # The second answer only counts if it has more verified sources and still answers.
        better = second if second.found and _verified(second) > _verified(first) else first
        assert second.generation is not None  # noqa: S101 - it came from the model
        # Time and tokens of both requests: that is what the repair costs.
        both = replace(
            better.generation or first.generation,
            latency_ms=first.generation.latency_ms + second.generation.latency_ms,
            input_tokens=_add(first.generation.input_tokens, second.generation.input_tokens),
            output_tokens=_add(first.generation.output_tokens, second.generation.output_tokens),
        )
        return replace(better, generation=both, repaired=True)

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


def needs_repair(answer: Answer) -> bool:
    return (
        answer.found
        and not answer.truncated
        and answer.generation is not None
        and any(citation.problem in REPAIRABLE for citation in answer.citations)
    )


def _verified(answer: Answer) -> int:
    return sum(citation.verified for citation in answer.citations)


def _add(first: int | None, second: int | None) -> int | None:
    return None if first is None or second is None else first + second
