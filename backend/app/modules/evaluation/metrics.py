"""Retrieval metrics on pages: did the search bring a page with the answer near the top?

A search returns chunks, the dataset knows pages. A chunk covers the pages from page_start to
page_end, so it finds every evidence page in that range.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from statistics import mean

from app.modules.evaluation.dataset import Question


@dataclass(frozen=True)
class FoundPages:
    """One search result, by the dataset's id of its document."""

    document: str
    page_start: int
    page_end: int

    def covers(self, document: str, page: int) -> bool:
        return document == self.document and self.page_start <= page <= self.page_end


def _evidence(question: Question) -> set[tuple[str, int]]:
    return {(evidence.document, evidence.page) for evidence in question.evidence}


def recall_at(question: Question, results: Sequence[FoundPages], k: int) -> float:
    """1 if the first k results contain a page with the answer, else 0.

    For multi_page questions the answer needs every evidence page, so it is the share of them
    that the first k results contain.
    """
    wanted = _evidence(question)
    found = {page for page in wanted if any(result.covers(*page) for result in results[:k])}
    if question.type == "multi_page":
        return len(found) / len(wanted)
    return 1.0 if found else 0.0


def first_hit(question: Question, results: Sequence[FoundPages]) -> int | None:
    """The rank (from 1) of the first result with an evidence page."""
    wanted = _evidence(question)
    for rank, result in enumerate(results, start=1):
        if any(result.covers(*page) for page in wanted):
            return rank
    return None


@dataclass(frozen=True)
class QuestionResult:
    question: Question
    first_hit: int | None
    recall_at_1: float
    recall_at_5: float
    milliseconds: float

    @property
    def reciprocal_rank(self) -> float:
        return 1 / self.first_hit if self.first_hit else 0.0


def score(question: Question, results: Sequence[FoundPages], milliseconds: float) -> QuestionResult:
    return QuestionResult(
        question=question,
        first_hit=first_hit(question, results),
        recall_at_1=recall_at(question, results, 1),
        recall_at_5=recall_at(question, results, 5),
        milliseconds=milliseconds,
    )


@dataclass(frozen=True)
class Summary:
    questions: int
    recall_at_1: float
    recall_at_5: float
    mrr: float  # over the results that were asked for
    median_milliseconds: float


def summarize(results: Iterable[QuestionResult]) -> Summary | None:
    """None for an empty group: an average of nothing would look like a result."""
    results = list(results)
    if not results:
        return None
    times = sorted(result.milliseconds for result in results)
    return Summary(
        questions=len(results),
        recall_at_1=mean(result.recall_at_1 for result in results),
        recall_at_5=mean(result.recall_at_5 for result in results),
        mrr=mean(result.reciprocal_rank for result in results),
        median_milliseconds=times[len(times) // 2],
    )


def by_group(
    results: Iterable[QuestionResult], key: Callable[[QuestionResult], str]
) -> dict[str, Summary]:
    groups: dict[str, list[QuestionResult]] = {}
    for result in results:
        groups.setdefault(key(result), []).append(result)
    return {
        name: summary
        for name, group in sorted(groups.items())
        if (summary := summarize(group)) is not None
    }
