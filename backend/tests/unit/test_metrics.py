from typing import Any

import pytest

from app.modules.evaluation.dataset import Question
from app.modules.evaluation.metrics import (
    FoundPages,
    by_group,
    first_hit,
    recall_at,
    score,
    summarize,
)


def question(*pages: tuple[str, int], **changes: Any) -> Question:
    return Question.model_validate(
        {
            "id": "q-01",
            "split": "dev",
            "language": "tr",
            "type": "multi_page" if len(pages) > 1 else "fact",
            "question": "Kaç gün?",
            "answer": "Otuz.",
            "answer_format": "text",
            "evidence": [
                {"document": document, "page": page, "quote": "a quote long enough"}
                for document, page in pages
            ],
            "status": "draft",
            **changes,
        }
    )


def found(document: str, start: int, end: int | None = None) -> FoundPages:
    return FoundPages(document, start, end or start)


def test_a_chunk_finds_every_page_it_covers() -> None:
    wanted = question(("law", 7))

    assert recall_at(wanted, [found("law", 6, 8)], 1) == 1
    assert recall_at(wanted, [found("law", 8, 9)], 1) == 0
    assert recall_at(wanted, [found("other", 7)], 1) == 0  # same page, other document


def test_recall_counts_only_the_first_k_results() -> None:
    wanted = question(("law", 7))
    results = [found("law", n) for n in [1, 2, 3, 4, 5, 7]]

    assert recall_at(wanted, results, 5) == 0
    assert recall_at(wanted, results, 6) == 1
    assert first_hit(wanted, results) == 6


def test_any_page_answers_a_single_page_question() -> None:
    wanted = question(("law", 8), ("law", 17), type="fact")

    assert recall_at(wanted, [found("law", 17)], 1) == 1


def test_a_multi_page_question_needs_all_its_pages() -> None:
    wanted = question(("law", 5), ("law", 6))

    assert recall_at(wanted, [found("law", 5)], 5) == 0.5
    assert recall_at(wanted, [found("law", 5), found("law", 6)], 5) == 1
    assert recall_at(wanted, [found("law", 5, 6)], 1) == 1  # one chunk over both pages


def test_summary_and_groups() -> None:
    wanted = question(("law", 3))
    hit_second = score(wanted, [found("law", 1), found("law", 3)], milliseconds=10)
    missed = score(question(("law", 9), language="en"), [found("law", 1)], milliseconds=30)

    summary = summarize([hit_second, missed])

    assert summary is not None
    assert (summary.recall_at_1, summary.recall_at_5) == (0, 0.5)
    assert summary.mrr == pytest.approx(0.25)  # (1/2 + 0) / 2
    assert summary.median_milliseconds == 30
    assert summarize([]) is None
    groups = by_group([hit_second, missed], lambda result: result.question.language)
    assert {name: group.recall_at_5 for name, group in groups.items()} == {"en": 0, "tr": 1}
