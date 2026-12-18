"""A provider without a model, for tests and for a stack without one. Never costs money."""

import re
import time
from collections.abc import AsyncIterator, Callable

from app.modules.providers.llm.base import (
    FinishReason,
    GenerationRequest,
    GenerationResult,
    StreamEvent,
    TextPart,
)

Answer = Callable[[GenerationRequest], str]
# A word with the spaces or line breaks after it, so that joining gives the text back.
_WORD = re.compile(r"\S+\s*")

_FIRST_SOURCE = re.compile(r'<source id="S1"[^>]*>\n(.*?)\n</source>', re.DOTALL)
_PARAGRAPHS = re.compile(r"\n\s*\n")
_SENTENCE = re.compile(r"[^.!?]*\w[^.!?]*[.!?]?")


def cite_first_source(request: GenerationRequest) -> str:
    """An answer in the form of the prompts, from the first sentence of S1, which is in S1.

    For a stack without a model, such as the end-to-end tests: the whole way from the question
    to a verified source on the screen runs, only the model is missing.
    """
    found = _FIRST_SOURCE.search(last_user_text(request))
    # A sentence may run over several lines of the page, but not over a paragraph or heading.
    paragraphs = _PARAGRAPHS.split(found.group(1)) if found else []
    sentences = [" ".join(m.group().split()) for p in paragraphs for m in _SENTENCE.finditer(p)]
    sentence = next((s for s in sentences if len(s.split()) >= 5), None)
    if sentence is None:
        return "NOT_FOUND"
    return f'From the documents: {sentence} [S1]\n---\n[S1] "{sentence}"'


def last_user_text(request: GenerationRequest) -> str:
    """The default answer: the question repeated, so that a test can see what arrived."""
    for message in reversed(request.messages):
        if message.role == "user":
            return "".join(part.text for part in message.parts if isinstance(part, TextPart))
    return ""


class FakeLLMProvider:
    """Counts one word as one token, which is enough to test limits and counting."""

    def __init__(self, answer: Answer = last_user_text, *, model: str = "fake") -> None:
        self._answer = answer
        self._model = model
        self.requests: list[GenerationRequest] = []

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        started = time.perf_counter()
        words, finish = self._words(request)
        return self._result(request, words, finish, started, first_token_ms=None)

    async def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]:
        started = time.perf_counter()
        words, finish = self._words(request)
        first_token_ms = None
        for word in words:
            if first_token_ms is None:
                first_token_ms = (time.perf_counter() - started) * 1000
            yield StreamEvent(delta=word)
        yield StreamEvent(result=self._result(request, words, finish, started, first_token_ms))

    async def health_check(self) -> bool:
        return True

    def _words(self, request: GenerationRequest) -> tuple[list[str], FinishReason]:
        self.requests.append(request)
        text = self._answer(request).strip()
        words = _WORD.findall(text)
        if len(words) > request.max_output_tokens:
            cut = words[: request.max_output_tokens]
            cut[-1] = cut[-1].rstrip()
            return cut, "length"
        return words, "stop"

    def _result(
        self,
        request: GenerationRequest,
        words: list[str],
        finish: FinishReason,
        started: float,
        first_token_ms: float | None,
    ) -> GenerationResult:
        prompt = " ".join(
            part.text
            for message in request.messages
            for part in message.parts
            if isinstance(part, TextPart)
        )
        return GenerationResult(
            content="".join(words),
            served_model=self._model,
            finish_reason=finish,
            input_tokens=len(prompt.split()),
            output_tokens=len(words),
            latency_ms=(time.perf_counter() - started) * 1000,
            time_to_first_token_ms=first_token_ms,
        )
