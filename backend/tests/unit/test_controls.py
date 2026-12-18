"""Closed-book and oracle controls, and whether a wrong answer is the search's or the model's."""

import json
from collections.abc import Collection
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from app.cli import cli
from app.modules.evaluation.benchmark import ceiling, plan_run
from app.modules.evaluation.dataset import Dataset, Evidence
from app.modules.evaluation.experiment import RunConfig
from app.modules.evaluation.reports import Scored, attribute, score_report
from app.modules.providers.llm.config import ModelConfig
from tests.unit.test_correctness import DATASET, kurul

QUESTIONS = ["q-01", "q-03", "q-04", "q-05"]
CONTROLS = Dataset.model_validate(
    {
        **DATASET.model_dump(exclude={"questions"}),
        "questions": [kurul(id=question_id) for question_id in QUESTIONS],
    }
)


def records(right: Collection[str], retrieved: Collection[str]) -> list[dict[str, Any]]:
    return [
        {
            "id": question_id,
            "found": True,
            "text": "Dokuz üye [S1]." if question_id in right else "Yedi üye [S1].",
            "grounded": question_id in right,
            "retrieved": question_id in retrieved,
        }
        for question_id in QUESTIONS
    ]


def scored(right: Collection[str], retrieved: Collection[str] = ()) -> list[Scored]:
    return score_report({"questions": records(right, retrieved)}, CONTROLS)


def test_a_run_key_names_its_control() -> None:
    assert RunConfig(model="m", rerank=False).key("answer-v2") == "m-answer-v2-s5-norerank"
    assert RunConfig(model="m", context="oracle").key("answer-v2") == "m-answer-v2-oracle"
    assert (
        RunConfig(model="m", context="closed_book").key("closed-book-v1")
        == "m-closed-book-v1-closedbook"
    )


def test_closed_book_has_its_own_prompt_and_nothing_to_read() -> None:
    closed = RunConfig(model="m", context="closed_book")

    assert closed.prompt_version("answer-v2", "answer-pages-v1") == "closed-book-v1"
    assert not closed.searches
    assert RunConfig(model="m", context="oracle").searches  # for unanswerable questions
    with pytest.raises(ValidationError, match="no sources"):
        RunConfig(model="m", context="closed_book", repair=True)


def test_runs_started_before_the_controls_keep_their_fingerprint() -> None:
    assert "context" not in RunConfig(model="m").fingerprint()
    assert RunConfig(model="m", context="oracle").fingerprint()["context"] == "oracle"


PAID = ModelConfig(
    id="paid",
    label="Paid",
    provider="fake",
    model="x",
    hosted=True,
    input_usd_per_mtok=1.0,
    output_usd_per_mtok=1.0,
)


def test_the_ceiling_follows_what_the_model_is_given() -> None:
    def cost(question: Any, **settings: Any) -> Decimal:
        plan = plan_run(RunConfig(model="paid", rerank=False, **settings), [PAID], reranker=False)
        return ceiling(plan, question)

    two_pages = kurul(
        type="multi_page",
        evidence=[
            Evidence(document="law", page=1, quote="Kurul, dokuz üyeden oluşur."),
            Evidence(document="law", page=2, quote="Kurul, dokuz üyeden oluşur."),
        ],
    )

    assert cost(kurul(), context="closed_book") < cost(kurul(), context="oracle")
    assert cost(kurul(), context="oracle") < cost(two_pages, context="oracle")
    assert cost(kurul(), context="closed_book") < cost(kurul())


def test_a_wrong_answer_is_put_down_to_the_search_or_the_model() -> None:
    normal = scored(right={"q-01"}, retrieved={"q-01", "q-04"})
    oracle = scored(right={"q-01", "q-03", "q-04"})
    closed_book = scored(right={"q-01"})

    causes = {a.question_id: (a.cause, a.by_heart) for a in attribute(normal, oracle, closed_book)}

    assert causes == {
        "q-01": ("right", True),
        "q-03": ("search_missed", False),
        "q-04": ("search_noise", False),
        "q-05": ("model", False),
    }
    assert {a.by_heart for a in attribute(normal, oracle)} == {None}


def test_the_attribute_command(tmp_path: Path) -> None:
    directory = tmp_path / "tiny"
    directory.mkdir()
    manifest = CONTROLS.model_dump(mode="json", exclude={"questions"})
    (directory / "documents.json").write_text(json.dumps(manifest), encoding="utf-8")
    (directory / "questions.jsonl").write_text(
        "\n".join(q.model_dump_json() for q in CONTROLS.questions), encoding="utf-8"
    )
    files = {}
    for name, right in [("normal", {"q-01"}), ("oracle", {"q-01", "q-03"}), ("closed", set())]:
        files[name] = tmp_path / f"{name}.jsonl"
        files[name].write_text(
            "\n".join(json.dumps(r) for r in records(right, set())), encoding="utf-8"
        )

    result = CliRunner().invoke(
        cli,
        [
            "dataset",
            "attribute",
            str(directory),
            str(files["normal"]),
            str(files["oracle"]),
            "--closed-book",
            str(files["closed"]),
        ],
    )

    assert result.exit_code == 0, result.output
    assert "4 questions with answer keys in both runs" in result.output
    assert "  1  25%  search: the page with the answer was not among the sources" in result.output
    assert "      q-03" in result.output
    assert "  2  50%  model" in result.output
    assert "right without documents 0% (0-0), 4 questions" in result.output
