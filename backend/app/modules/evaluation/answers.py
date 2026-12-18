"""Answers every question of a dataset with one model and prompt, and measures the answers.

For each question, search and model are measured apart: was a page with the answer among the
sources (search), and did the answer cite that page with a verified quote (model). Whether the
answer is also right in substance needs a judge, which comes with the benchmark (M4); until then
the answers are in the report, to be read.
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from statistics import mean, median
from typing import Any
from uuid import UUID

from app.modules.answering.citations import Citation
from app.modules.answering.context import Source
from app.modules.answering.service import Answer, AnswerService
from app.modules.evaluation.dataset import Dataset, Question


@dataclass(frozen=True)
class AnswerResult:
    question: Question
    answer: Answer
    seconds: float  # search and answer together

    @property
    def answerable(self) -> bool:
        return self.question.type != "unanswerable"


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
        started = time.perf_counter()
        sources = service.find_sources(
            workspace_id=workspace_id,
            question=question.question,
            document_ids=list(documents.values()),
        )
        answer = asyncio.run(service.generate(question.question, sources, repair=repair))
        result = AnswerResult(question, answer, time.perf_counter() - started)
        results.append(result)
        on_question(number, len(questions), result)
    return results


@dataclass(frozen=True)
class AnswerSummary:
    answerable: int
    retrieved: float  # share of answerable questions with a page of the answer in the sources
    answered: float  # share of answerable questions that got an answer, not "not found"
    grounded: float  # share of answerable questions whose answer cites the answer's page
    grounded_if_retrieved: float | None  # the same, only where the search found the page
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


TABLE_HEADER = (
    "| Model | Prompt | Sources | Rerank | Repair | Retrieved | Answered | Grounded "
    "| Grounded if retrieved | Abstained | Verified quotes | Weak quotes | Median s |\n"
    "|---|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"
)


def table_row(settings: Settings, summary: AnswerSummary) -> str:
    """One line of the comparison table in experiments/results/answers.md."""
    return (
        f"| {settings.model_label} | {settings.prompt} | {settings.sources} | "
        f"{'yes' if settings.rerank else 'no'} | {'yes' if settings.repair else 'no'} | "
        f"{_percent(summary.retrieved)} | {_percent(summary.answered)} | "
        f"{_percent(summary.grounded)} | {_percent(summary.grounded_if_retrieved)} | "
        f"{_percent(summary.abstained)} | {_percent(summary.verified)} | "
        f"{_percent(summary.weak)} | {summary.median_seconds:.1f} |"
    )


EXPLANATION = """\
Percentages. Retrieved, Answered and Grounded are shares of the questions that have an answer;
Abstained is the share of unanswerable questions answered with "not in the documents".

- Retrieved: a page with the answer was among the sources given to the model (search).
- Answered: the model gave an answer instead of "not found".
- Grounded: the answer cites a page with the answer, with a quote that is really there.
- Grounded if retrieved: the same, only for questions where the search found the page (model).
- Verified quotes: share of all citations whose quote was found in its source.
- Weak quotes: share of verified quotes with fewer than five words, often headings.

Grounded does not prove that the answer is right in substance; that needs a judge (M4).
"""


def markdown(settings: Settings, results: Sequence[AnswerResult], scorer: Scorer) -> str:
    summary = summarize(results, scorer)
    lines = [
        EXPLANATION,
        TABLE_HEADER,
        table_row(settings, summary),
        "",
        "| Question | Type | Retrieved | Answered | Grounded | Citations | Seconds |",
        "|---|---|---|---|---|---|---:|",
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
            f"{_mark(scorer.grounded(result)) if result.answerable else ''} | "
            f"{citations} | {result.seconds:.1f} |"
        )
    return "\n".join(lines) + "\n"


def _mark(value: bool) -> str:
    return "yes" if value else "no"


def as_json(results: Sequence[AnswerResult], scorer: Scorer) -> dict[str, Any]:
    """Every answer as the model wrote it, to read why a setting won or lost."""
    return {
        "summary": summarize(results, scorer).__dict__,
        "questions": [
            {
                "id": result.question.id,
                "type": result.question.type,
                "expected": result.question.answer,
                "found": result.answer.found,
                "text": result.answer.text,
                "output": result.answer.generation.content if result.answer.generation else None,
                "retrieved": scorer.retrieved(result) if result.answerable else None,
                "grounded": scorer.grounded(result) if result.answerable else None,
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
                "input_tokens": (
                    result.answer.generation.input_tokens if result.answer.generation else None
                ),
                "output_tokens": (
                    result.answer.generation.output_tokens if result.answer.generation else None
                ),
            }
            for result in results
        ],
    }
