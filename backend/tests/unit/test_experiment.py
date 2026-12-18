"""Experiment files, continuing a stopped run, and errors counted as wrong."""

import json
from pathlib import Path
from typing import Any

import pytest

from app.modules.evaluation.experiment import (
    ExperimentError,
    RunConfig,
    RunStore,
    error_record,
    load_experiment,
    summary_row,
)
from app.modules.evaluation.reports import score_report
from tests.unit.test_correctness import DATASET

REPOSITORY = Path(__file__).parents[3]


def test_the_experiment_in_the_repository_is_valid() -> None:
    experiment = load_experiment(REPOSITORY / "experiments" / "configs" / "prompts.yaml")

    assert experiment.dataset == (REPOSITORY / "datasets" / "mini").resolve()
    assert [run.key(run.prompt) for run in experiment.runs] == [
        "llama3-8b-answer-v1-s5-norerank",
        "llama3-8b-answer-v2-s5-norerank",
    ]
    controls = load_experiment(REPOSITORY / "experiments" / "configs" / "controls.yaml")
    assert [run.key(run.prompt_version("answer-v2", "")) for run in controls.runs] == [
        "llama3-8b-answer-v1-s5-norerank",
        "llama3-8b-answer-v1-oracle",
        "llama3-8b-closed-book-v1-closedbook",
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("name: x\ndataset: d\nruns: []\n", "at least 1"),
        ("name: ok-name\ndataset: d\nruns:\n  - model: m\n    temprature: 0\n", "Extra inputs"),
        ("name: [\n", "while parsing"),
    ],
)
def test_mistakes_in_an_experiment_are_reported(tmp_path: Path, text: str, message: str) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(ExperimentError, match=message):
        load_experiment(path)


META: dict[str, Any] = {"dataset": {"questions_sha256": "a"}, "settings": {"model": "m"}}


def test_a_stopped_run_continues_with_the_questions_left(tmp_path: Path) -> None:
    store = RunStore(tmp_path, RunConfig(model="m").key("answer-v2"))
    store.start(META, "abc")
    store.add({"id": "q-01", "found": True})
    with store.answers.open("a", encoding="utf-8") as file:
        file.write('{"id": "q-02", "fou')  # the process died while writing

    again = RunStore(tmp_path, "m-answer-v2-s5")
    again.start(META, "def")

    assert again.done() == {"q-01"}  # q-02 is asked again
    assert json.loads(again.meta.read_text(encoding="utf-8"))["git_shas"] == ["abc", "def"]


def test_a_run_does_not_continue_with_another_setting(tmp_path: Path) -> None:
    RunStore(tmp_path, "run").start(META, None)
    changed = META | {"dataset": {"questions_sha256": "b"}}

    with pytest.raises(ExperimentError, match="dataset changed"):
        RunStore(tmp_path, "run").start(changed, None)


def test_errors_count_as_wrong_and_can_be_asked_again(tmp_path: Path) -> None:
    store = RunStore(tmp_path, "run")
    store.add({"id": "q-01", "found": True, "text": "Dokuz.", "grounded": True, "seconds": 1.0})
    store.add(error_record("q-02", "unanswerable", TimeoutError("model"), 300.0))

    scored = score_report({"questions": store.records()}, DATASET)
    row = summary_row("run", store.records(), DATASET, 2)

    assert [s.error for s in scored] == [False, True]
    assert scored[1].abstained is False  # an error is not a right "not found"
    assert (
        "| run | 2/2 | 100 (100-100) | 100 (100-100) | 100 (100-100) | 0 (0-0) | 1 | 1.0 |" == row
    )
    assert store.drop_errors() == 1
    assert store.done() == {"q-01"}
