"""Asks every question of a dataset with several search settings and measures the results."""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.db.repositories.search import DEFAULT_SPARSE_RANKING, SparseRanking
from app.modules.evaluation.dataset import Dataset
from app.modules.evaluation.metrics import (
    FoundPages,
    QuestionResult,
    Summary,
    by_group,
    score,
    summarize,
)
from app.modules.retrieval.service import RetrievalService, SearchMode

# Enough for MRR and Recall@5, and the most that the API returns without reranking.
RESULTS = 10


@dataclass(frozen=True)
class Variant:
    name: str
    mode: SearchMode
    rerank: bool = False
    sparse_ranking: SparseRanking = DEFAULT_SPARSE_RANKING


VARIANTS = (
    Variant("dense", "dense"),
    Variant("sparse (ts_rank_cd)", "sparse", sparse_ranking="ts_rank_cd"),
    Variant("sparse (ts_rank)", "sparse", sparse_ranking="ts_rank"),
    Variant("sparse (BM25)", "sparse", sparse_ranking="bm25"),
    Variant("hybrid (ts_rank_cd)", "hybrid", sparse_ranking="ts_rank_cd"),
    Variant("hybrid (ts_rank)", "hybrid", sparse_ranking="ts_rank"),
    Variant("hybrid (BM25)", "hybrid", sparse_ranking="bm25"),
    Variant("hybrid (ts_rank) + rerank", "hybrid", rerank=True, sparse_ranking="ts_rank"),
)


@dataclass(frozen=True)
class VariantResult:
    variant: Variant
    results: list[QuestionResult]

    @property
    def summary(self) -> Summary | None:
        return summarize(self.results)


def run(
    service: RetrievalService,
    *,
    workspace_id: UUID,
    dataset: Dataset,
    documents: Mapping[str, UUID],
    variants: Sequence[Variant],
    on_question: Callable[[Variant, int], None] = lambda *_: None,
) -> list[VariantResult]:
    """Searches only the documents of the dataset, even if the workspace has others."""
    dataset_ids = {uuid: dataset_id for dataset_id, uuid in documents.items()}
    questions = [question for question in dataset.questions if question.type != "unanswerable"]
    report = []
    for variant in variants:
        results = []
        for number, question in enumerate(questions, start=1):
            started = time.perf_counter()
            found = service.search(
                workspace_id=workspace_id,
                query=question.question,
                document_ids=list(documents.values()),
                mode=variant.mode,
                rerank=variant.rerank,
                sparse_ranking=variant.sparse_ranking,
                limit=RESULTS,
            )
            milliseconds = (time.perf_counter() - started) * 1000
            pages = [
                FoundPages(
                    dataset_ids[hit.chunk.document_id], hit.chunk.page_start, hit.chunk.page_end
                )
                for hit in found.hits
            ]
            results.append(score(question, pages, milliseconds))
            on_question(variant, number)
        report.append(VariantResult(variant, results))
    return report


def _cross_language(dataset: Dataset) -> Callable[[QuestionResult], str]:
    def key(result: QuestionResult) -> str:
        question = result.question
        languages = {dataset.document(e.document).language for e in question.evidence}
        same = languages == {question.language}
        return "same language" if same else "other language"

    return key


GROUPS: dict[str, Callable[[Dataset], Callable[[QuestionResult], str]]] = {
    "type": lambda _: lambda result: result.question.type,
    "question language": lambda _: lambda result: result.question.language,
    "document language": _cross_language,
}


def _percent(value: float) -> str:
    return f"{value * 100:.1f}"


def markdown(dataset: Dataset, report: Sequence[VariantResult]) -> str:
    answerable = sum(question.type != "unanswerable" for question in dataset.questions)
    lines = [
        f"{answerable} questions with an answer; unanswerable ones are left out. "
        "Recall in percent; for multi_page questions, the share of their pages.",
        "",
        "| Search | Recall@1 | Recall@5 | MRR@10 | Median ms |",
        "|---|---:|---:|---:|---:|",
    ]
    for entry in report:
        if (summary := entry.summary) is None:
            continue
        lines.append(
            f"| {entry.variant.name} | {_percent(summary.recall_at_1)} | "
            f"{_percent(summary.recall_at_5)} | {summary.mrr:.3f} | "
            f"{summary.median_milliseconds:.0f} |"
        )
    for title, make_key in GROUPS.items():
        key = make_key(dataset)
        groups = [by_group(entry.results, key) for entry in report]
        names = sorted({name for group in groups for name in group})
        counts = {name: next(g[name].questions for g in groups if name in g) for name in names}
        lines += [
            "",
            f"Recall@5 by {title}:",
            "",
            "| Search | " + " | ".join(f"{name} ({counts[name]})" for name in names) + " |",
            "|---|" + "---:|" * len(names),
        ]
        for entry, group in zip(report, groups, strict=True):
            cells = [_percent(group[name].recall_at_5) if name in group else "" for name in names]
            lines.append(f"| {entry.variant.name} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def as_json(report: Sequence[VariantResult]) -> list[dict[str, Any]]:
    """Every question with its result, to find out later why a setting won or lost."""
    return [
        {
            "variant": entry.variant.__dict__,
            "summary": entry.summary.__dict__ if entry.summary else None,
            "questions": [
                {
                    "id": result.question.id,
                    "first_hit": result.first_hit,
                    "recall_at_1": result.recall_at_1,
                    "recall_at_5": result.recall_at_5,
                    "milliseconds": round(result.milliseconds, 1),
                }
                for result in entry.results
            ],
        }
        for entry in report
    ]
