"""Answers every question of a dataset with one model and prompt, and measures the answers.

For each question, search and model are measured apart: was a page with the answer among the
sources (search), and did the answer cite that page with a verified quote (model). Whether the
answer is right in substance is checked with the key parts of the expected answer (see
correctness.py); open answers without keys need a judge (M4).
"""

import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from statistics import mean, median
from typing import Any
from uuid import UUID

from app.modules.answering.citations import Citation
from app.modules.answering.context import Source
from app.modules.answering.service import Answer, AnswerService
from app.modules.evaluation.correctness import missing_keys
from app.modules.evaluation.dataset import Context, Dataset, Question
from app.modules.evaluation.stats import interval

_MARKER = re.compile(r"\[S\d+\]")


def check_answer(question: Question, found: bool, text: str) -> tuple[bool | None, list[str]]:
    """(right, keys that are missing). None: unanswerable, or no keys to check with."""
    if question.type == "unanswerable" or not question.answer_keys:
        return None, []
    if not found:
        return False, list(question.answer_keys)
    # "[S1]" would read as the number 1.
    missing = missing_keys(question.answer_keys, _MARKER.sub(" ", text), question.language)
    return not missing, missing


@dataclass(frozen=True)
class AnswerResult:
    question: Question
    answer: Answer
    seconds: float  # search and answer together

    @property
    def answerable(self) -> bool:
        return self.question.type != "unanswerable"

    @property
    def correct(self) -> bool | None:
        return check_answer(self.question, self.answer.found, self.answer.text)[0]

    @property
    def missing_keys(self) -> list[str]:
        return check_answer(self.question, self.answer.found, self.answer.text)[1]


@dataclass(frozen=True)
class Settings:
    """What the run measured. Written into the report."""

    model_id: str
    model_label: str
    prompt: str
    sources: int
    rerank: bool
    repair: bool


def _covers(source: Source, page: int) -> bool:
    return source.page_start <= page <= source.page_end


class Scorer:
    """Knows which dataset document each uploaded document is."""

    def __init__(self, documents: Mapping[str, UUID]) -> None:
        self._dataset_ids = {uuid: dataset_id for dataset_id, uuid in documents.items()}

    def _evidence_in(self, question: Question, source: Source, page: int | None = None) -> bool:
        document = self._dataset_ids.get(source.document_id)
        return any(
            evidence.document == document
            and (evidence.page == page if page is not None else _covers(source, evidence.page))
            for evidence in question.evidence
        )

    def retrieved(self, result: AnswerResult) -> bool:
        """A page with the answer was among the sources that the model read."""
        return any(self._evidence_in(result.question, s) for s in result.answer.sources)

    def grounded(self, result: AnswerResult) -> bool:
        """The answer cites a page with the answer, with a quote that is really there."""
        return any(self._cited_evidence(result.question, c) for c in result.answer.citations)

    def _cited_evidence(self, question: Question, citation: Citation) -> bool:
        if not citation.verified or citation.source is None:
            return False
        source = citation.source
        if source.page_start == source.page_end or citation.page is None:
            return self._evidence_in(question, source)
        return self._evidence_in(question, source, citation.page)


def run(
    service: AnswerService,
    *,
    workspace_id: UUID,
    dataset: Dataset,
    documents: Mapping[str, UUID],
    repair: bool = False,
    limit: int | None = None,
    on_question: Callable[[int, int, AnswerResult], None] = lambda *_: None,
) -> list[AnswerResult]:
    """Every question, unanswerable ones too: saying "not in the documents" is measured as well.

    Questions run one after the other: a local model answers one at a time anyway, and the
    times stay comparable.
    """
    import asyncio

    questions = dataset.questions[:limit] if limit else dataset.questions
    results = []
    for number, question in enumerate(questions, start=1):
        result = asyncio.run(answer_question(service, workspace_id, question, documents, repair))
        results.append(result)
        on_question(number, len(questions), result)
    return results


async def answer_question(
    service: AnswerService,
    workspace_id: UUID,
    question: Question,
    documents: Mapping[str, UUID],
    repair: bool,
    context: Context = "retrieval",
) -> AnswerResult:
    """With context closed_book, the model gets no sources; with oracle, the pages of the
    question's evidence instead of the search results (see experiment.py). An unanswerable
    question has no such pages, so oracle searches for it as usual: abstaining is measured
    the same way in both."""
    started = time.perf_counter()
    if context == "closed_book":
        answer = await service.generate_closed_book(question.question)
        return AnswerResult(question, answer, time.perf_counter() - started)
    if context == "oracle" and question.evidence:
        pages = list(dict.fromkeys((documents[e.document], e.page) for e in question.evidence))
        sources = service.page_sources(question.question, pages)
    else:
        sources = service.find_sources(
            workspace_id=workspace_id,
            question=question.question,
            document_ids=list(documents.values()),
        )
    answer = await service.generate(question.question, sources, repair=repair)
    return AnswerResult(question, answer, time.perf_counter() - started)


@dataclass(frozen=True)
class AnswerSummary:
    answerable: int
    retrieved: float  # share of answerable questions with a page of the answer in the sources
    answered: float  # share of answerable questions that got an answer, not "not found"
    grounded: float  # share of answerable questions whose answer cites the answer's page
    grounded_if_retrieved: float | None  # the same, only where the search found the page
    checked: int  # answerable questions with answer keys
    correct: float | None  # share of those whose answer has every key
    correct_interval: tuple[float, float] | None  # 95% bootstrap interval
    supported: float | None  # share of those that are right and grounded: the goal
    supported_interval: tuple[float, float] | None
    unanswerable: int
    abstained: float | None  # share of unanswerable questions answered with "not found"
    citations: int
    verified: float | None  # share of all citations whose quote was found
    weak: float | None  # share of verified citations with a very short quote
    repaired: int  # answers for which a second request was sent
    median_seconds: float
    mean_output_tokens: float | None


def _share(values: Sequence[bool]) -> float:
    return sum(values) / len(values) if values else 0.0


def summarize(results: Sequence[AnswerResult], scorer: Scorer) -> AnswerSummary:
    answerable = [r for r in results if r.answerable]
    unanswerable = [r for r in results if not r.answerable]
    retrieved = [r for r in answerable if scorer.retrieved(r)]
    citations = [c for r in results for c in r.answer.citations]
    verified = [c for c in citations if c.verified]
    correct = [r.correct for r in answerable if r.correct is not None]
    supported = [
        bool(r.correct) and scorer.grounded(r) for r in answerable if r.correct is not None
    ]
    tokens = [
        r.answer.generation.output_tokens
        for r in results
        if r.answer.generation and r.answer.generation.output_tokens is not None
    ]
    return AnswerSummary(
        answerable=len(answerable),
        retrieved=_share([scorer.retrieved(r) for r in answerable]),
        answered=_share([r.answer.found for r in answerable]),
        grounded=_share([scorer.grounded(r) for r in answerable]),
        grounded_if_retrieved=(
            _share([scorer.grounded(r) for r in retrieved]) if retrieved else None
        ),
        checked=len(correct),
        correct=_share(correct) if correct else None,
        correct_interval=interval(correct) if correct else None,
        supported=_share(supported) if supported else None,
        supported_interval=interval(supported) if supported else None,
        unanswerable=len(unanswerable),
        abstained=_share([not r.answer.found for r in unanswerable]) if unanswerable else None,
        citations=len(citations),
        verified=_share([c.verified for c in citations]) if citations else None,
        weak=_share([c.weak for c in verified]) if verified else None,
        repaired=sum(r.answer.repaired for r in results),
        median_seconds=median(r.seconds for r in results) if results else 0.0,
        mean_output_tokens=mean(tokens) if tokens else None,
    )


def _percent(value: float | None) -> str:
    return "" if value is None else f"{value * 100:.0f}"


def with_interval(value: float | None, bounds: tuple[float, float] | None) -> str:
    """ "59 (44-74)": the share and its 95% interval, in percent."""
    if value is None:
        return ""
    if bounds is None:
        return _percent(value)
    return f"{_percent(value)} ({_percent(bounds[0])}-{_percent(bounds[1])})"


TABLE_HEADER = (
    "| Model | Prompt | Sources | Rerank | Repair | Retrieved | Answered | Correct | Supported "
    "| Grounded | Grounded if retrieved | Abstained | Verified quotes | Weak quotes | Median s |\n"
    "|---|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
)


def table_row(settings: Settings, summary: AnswerSummary) -> str:
    """One line of the comparison table in experiments/results/answers.md."""
    return (
        f"| {settings.model_label} | {settings.prompt} | {settings.sources} | "
        f"{'yes' if settings.rerank else 'no'} | {'yes' if settings.repair else 'no'} | "
        f"{_percent(summary.retrieved)} | {_percent(summary.answered)} | "
        f"{with_interval(summary.correct, summary.correct_interval)} | "
        f"{with_interval(summary.supported, summary.supported_interval)} | "
        f"{_percent(summary.grounded)} | {_percent(summary.grounded_if_retrieved)} | "
        f"{_percent(summary.abstained)} | {_percent(summary.verified)} | "
        f"{_percent(summary.weak)} | {summary.median_seconds:.1f} |"
    )


EXPLANATION = """\
Percentages. Retrieved, Answered and Grounded are shares of the questions that have an answer;
Abstained is the share of unanswerable questions answered with "not in the documents".

- Retrieved: a page with the answer was among the sources given to the model (search).
- Answered: the model gave an answer instead of "not found".
- Correct: the answer has every key part of the expected answer (numbers, names, terms), with
  its 95% bootstrap interval in brackets. Only questions with answer keys count.
- Supported: correct and grounded together, the goal of DocGauge: a right answer with a quote
  from a page that holds it.
- Grounded: the answer cites a page with the answer, with a quote that is really there.
- Grounded if retrieved: the same, only for questions where the search found the page (model).
- Verified quotes: share of all citations whose quote was found in its source.
- Weak quotes: share of verified quotes with fewer than five words, often headings.

Grounded does not prove that the answer is right in substance, and Correct does not prove that
it says nothing wrong besides; reading the answers, or a judge (M4), does.
"""


def markdown(settings: Settings, results: Sequence[AnswerResult], scorer: Scorer) -> str:
    summary = summarize(results, scorer)
    lines = [
        EXPLANATION,
        TABLE_HEADER,
        table_row(settings, summary),
        "",
        "| Question | Type | Retrieved | Answered | Correct | Grounded | Citations | Seconds |",
        "|---|---|---|---|---|---|---|---:|",
    ]
    for result in results:
        citations = ", ".join(
            citation.label + ("" if citation.verified else f" ({citation.problem})")
            for citation in result.answer.citations
        )
        lines.append(
            f"| {result.question.id} | {result.question.type} | "
            f"{_mark(scorer.retrieved(result)) if result.answerable else ''} | "
            f"{_mark(result.answer.found)} | "
            f"{_correct_cell(result)} | "
            f"{_mark(scorer.grounded(result)) if result.answerable else ''} | "
            f"{citations} | {result.seconds:.1f} |"
        )
    return "\n".join(lines) + "\n"


def _mark(value: bool) -> str:
    return "yes" if value else "no"


def _correct_cell(result: AnswerResult) -> str:
    if result.correct is None:
        return ""
    if result.correct or not result.answer.found:
        return _mark(result.correct)
    return "no, without " + ", ".join(result.missing_keys)


def as_json(results: Sequence[AnswerResult], scorer: Scorer) -> dict[str, Any]:
    """Every answer as the model wrote it, to read why a setting won or lost."""
    return {
        "summary": summarize(results, scorer).__dict__,
        "questions": [record(result, scorer) for result in results],
    }


def record(result: AnswerResult, scorer: Scorer) -> dict[str, Any]:
    """One answer as the model wrote it, with its scores: a line of a report."""
    generation = result.answer.generation
    return {
        "id": result.question.id,
        "type": result.question.type,
        "expected": result.question.answer,
        "found": result.answer.found,
        "text": result.answer.text,
        "output": generation.content if generation else None,
        "served_model": generation.served_model if generation else None,
        "error": None,
        "retrieved": scorer.retrieved(result) if result.answerable else None,
        "grounded": scorer.grounded(result) if result.answerable else None,
        "correct": result.correct,
        "missing_keys": result.missing_keys,
        "repaired": result.answer.repaired,
        "sources": [f"{s.filename} p. {s.pages}" for s in result.answer.sources],
        "citations": [
            {
                "label": citation.label,
                "quote": citation.quote,
                "problem": citation.problem,
                "weak": citation.weak,
                "found_in": citation.found_in,
                "page": citation.page,
            }
            for citation in result.answer.citations
        ],
        "seconds": round(result.seconds, 2),
        "input_tokens": generation.input_tokens if generation else None,
        "output_tokens": generation.output_tokens if generation else None,
    }
