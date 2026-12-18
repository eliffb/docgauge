"""Scores saved answer reports again, and compares two of them question by question.

A report keeps every answer as the model wrote it, so a new way of scoring (such as answer keys)
can be applied to old runs without asking the model again. Only the dataset must have the same
questions; its version may differ, for example when keys were added.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.modules.evaluation.answers import check_answer
from app.modules.evaluation.dataset import Dataset
from app.modules.evaluation.stats import Difference, interval, paired


class ReportError(Exception):
    pass


@dataclass(frozen=True)
class Scored:
    question_id: str
    answerable: bool
    correct: bool | None  # None: unanswerable, or no answer keys
    grounded: bool | None  # None: unanswerable
    supported: bool | None  # right and grounded; None: unanswerable, or no answer keys
    abstained: bool | None  # None: answerable
    missing_keys: list[str]
    text: str
    error: bool = False  # counted as wrong everywhere, also on unanswerable questions


def score_report(report: Mapping[str, Any], dataset: Dataset) -> list[Scored]:
    saved_questions = report.get("questions") if isinstance(report, Mapping) else None
    if not isinstance(saved_questions, list) or not all("found" in q for q in saved_questions):
        raise ReportError("not a report of dataset answer")
    questions = {question.id: question for question in dataset.questions}
    scored = []
    for saved in saved_questions:
        question = questions.get(saved["id"])
        if question is None:
            raise ReportError(f"{saved['id']} is not a question of {dataset.name}")
        answerable = question.type != "unanswerable"
        found = bool(saved["found"])
        text = saved.get("text") or ""
        correct, missing = check_answer(question, found, text)
        if saved.get("error"):
            scored.append(
                Scored(
                    question_id=question.id,
                    answerable=answerable,
                    correct=False if correct is not None else None,
                    grounded=False if answerable else None,
                    supported=False if correct is not None else None,
                    abstained=None if answerable else False,
                    missing_keys=missing,
                    text="",
                    error=True,
                )
            )
            continue
        scored.append(
            Scored(
                question_id=question.id,
                answerable=answerable,
                correct=correct,
                grounded=bool(saved["grounded"]) if answerable else None,
                supported=None if correct is None else correct and bool(saved["grounded"]),
                abstained=None if answerable else not found,
                missing_keys=missing,
                text=text,
            )
        )
    return scored


METRICS = ("supported", "correct", "grounded", "abstained")


def values(scored: Sequence[Scored], metric: str) -> dict[str, bool]:
    """The questions that the metric applies to, with their outcome."""
    picked = {s.question_id: getattr(s, metric) for s in scored}
    return {question: value for question, value in picked.items() if value is not None}


@dataclass(frozen=True)
class Share:
    value: float
    low: float
    high: float
    questions: int


def share(outcomes: Mapping[str, bool]) -> Share | None:
    if not outcomes:
        return None
    numbers = [float(value) for value in outcomes.values()]
    low, high = interval(numbers)
    return Share(sum(numbers) / len(numbers), low, high, len(numbers))


@dataclass(frozen=True)
class Comparison:
    metric: str
    first: Share
    second: Share
    difference: Difference


def compare(first: Sequence[Scored], second: Sequence[Scored], metric: str) -> Comparison | None:
    """Only the questions that both reports answered count."""
    a, b = values(first, metric), values(second, metric)
    common = sorted(a.keys() & b.keys())
    if not common:
        return None
    a_common = {question: a[question] for question in common}
    b_common = {question: b[question] for question in common}
    first_share, second_share = share(a_common), share(b_common)
    if first_share is None or second_share is None:
        return None
    return Comparison(
        metric=metric,
        first=first_share,
        second=second_share,
        difference=paired(
            [float(a_common[q]) for q in common], [float(b_common[q]) for q in common]
        ),
    )
