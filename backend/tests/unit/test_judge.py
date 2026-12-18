"""The judge, its verdicts, and how far it agrees with a person (Cohen's kappa)."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from app.cli import cli
from app.config import get_settings
from app.modules.answering.prompts import load_prompt
from app.modules.evaluation.judge import JudgeError, judge, messages, parse_verdict
from app.modules.evaluation.stats import agreement, kappa
from app.modules.providers.llm import config as llm_config
from app.modules.providers.llm.base import GenerationRequest
from app.modules.providers.llm.config import ModelConfig
from app.modules.providers.llm.fake import FakeLLMProvider, last_user_text
from tests.unit.test_correctness import DATASET, kurul

PROMPT = load_prompt("judge-v2")
JUDGE = ModelConfig(id="judge", label="Judge", provider="fake", model="judge")


def test_kappa_is_agreement_beyond_chance() -> None:
    same = ["correct", "incorrect", "correct", "partial"]

    assert kappa(same, same) == 1.0
    # Half the items agree, as two raters who flip coins would: no agreement beyond chance.
    assert kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"]) == 0.0
    # The textbook example: 70% observed, 50% by chance.
    first = ["yes"] * 20 + ["yes"] * 5 + ["no"] * 10 + ["no"] * 15
    second = ["yes"] * 20 + ["no"] * 5 + ["yes"] * 10 + ["no"] * 15
    assert kappa(first, second) == pytest.approx(0.4)
    # Always the same label from both is full agreement, not division by zero.
    assert kappa(["a", "a"], ["a", "a"]) == 1.0


def test_high_agreement_on_a_rare_label_is_not_high_kappa() -> None:
    # 18 of 20 agree, but both say "correct" to nearly everything: chance alone gives 82%.
    person = ["correct"] * 18 + ["incorrect"] * 2
    judge_ = ["correct"] * 17 + ["incorrect", "correct", "incorrect"]

    result = agreement(person, judge_)

    assert result.observed == 0.9
    assert result.kappa < 0.5
    assert result.low <= result.kappa <= result.high


@pytest.mark.parametrize(
    ("output", "verdict"),
    [
        ('{"reason": "Same number.", "verdict": "correct"}', "correct"),
        ('Here is my grade:\n{"reason": "Half.", "verdict": "Partial"}\nDone.', "partial"),
        ("incorrect", "incorrect"),
        ('{"verdict": "maybe"} it is incorrect', "incorrect"),
    ],
)
def test_the_verdict_is_read_from_json_or_a_single_word(output: str, verdict: str) -> None:
    assert parse_verdict(output)[0] == verdict


@pytest.mark.parametrize("output", ["", "It is correct, or rather partial.", "{}"])
def test_an_output_without_one_verdict_is_an_error(output: str) -> None:
    with pytest.raises(JudgeError):
        parse_verdict(output)


def test_the_judge_reads_the_answer_without_source_markers() -> None:
    _, user = messages(PROMPT, kurul(), "Kurul dokuz üyeden oluşur [S1, S2].")

    assert "Reference answer: Dokuz üyeden." in user.parts[0].text  # type: ignore[union-attr]
    assert "Answer to grade: Kurul dokuz üyeden oluşur ." in user.parts[0].text  # type: ignore[union-attr]
    assert "[S1" not in user.parts[0].text  # type: ignore[union-attr]


def test_judge_v2_is_told_the_language_of_the_question() -> None:
    _, english = messages(PROMPT, kurul(language="en", answer="Nine (9)."), "Nine members.")
    _, old = messages(load_prompt("judge-v1"), kurul(), "Nine members.")

    assert "Question (English): Kurul" in english.parts[0].text  # type: ignore[union-attr]
    assert "at most partial" in PROMPT.system
    # judge-v1 grades the content alone and never names a language.
    assert "Question: Kurul" in old.parts[0].text  # type: ignore[union-attr]


def test_no_answer_is_incorrect_without_asking_the_judge() -> None:
    provider = FakeLLMProvider(lambda _: '{"reason": "", "verdict": "correct"}')

    silent = asyncio.run(judge(provider, JUDGE, PROMPT, kurul(), found=False, text=""))
    graded = asyncio.run(judge(provider, JUDGE, PROMPT, kurul(), found=True, text="Dokuz."))

    assert (silent.verdict, silent.asked) == ("incorrect", False)
    assert (graded.verdict, graded.asked, graded.correct) == ("correct", True, True)
    assert len(provider.requests) == 1


def grade(request: GenerationRequest) -> str:
    """A judge that finds "dokuz" right and anything else wrong."""
    answer = last_user_text(request).split("Answer to grade:")[1]
    verdict = "correct" if "dokuz" in answer.lower() else "incorrect"
    return json.dumps({"reason": "test", "verdict": verdict})


@pytest.fixture
def directory(tmp_path: Path) -> Path:
    folder = tmp_path / "tiny"
    folder.mkdir()
    manifest = DATASET.model_dump(mode="json", exclude={"questions"})
    (folder / "documents.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "questions.jsonl").write_text(
        "\n".join(q.model_dump_json() for q in DATASET.questions), encoding="utf-8"
    )
    return folder


def write_jsonl(path: Path, lines: list[dict[str, Any]]) -> Path:
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path


def test_judge_labels_and_calibrate_commands(
    directory: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "llm_models", [JUDGE])
    monkeypatch.setattr(llm_config, "build_provider", lambda _: FakeLLMProvider(grade))
    runs = [
        write_jsonl(
            tmp_path / f"run-{n}.jsonl",
            [
                {"id": "q-01", "found": True, "text": text},
                {"id": "q-02", "found": False, "text": ""},  # unanswerable: not graded
            ],
        )
        for n, text in [(1, "Dokuz üye [S1]."), (2, "Yedi üye, 9 değil [S1].")]
    ]
    sheet = tmp_path / "labels.jsonl"
    invoke = CliRunner().invoke

    drawn = invoke(
        cli,
        ["dataset", "labels", str(directory), *map(str, runs), "--out", str(sheet), "--count", "2"],
    )
    again = invoke(cli, ["dataset", "labels", str(directory), str(runs[0]), "--out", str(sheet)])
    judged_run = invoke(cli, ["dataset", "judge", str(directory), str(runs[1]), "--model", "judge"])

    assert drawn.exit_code == 0, drawn.output
    assert again.exit_code == 1  # never overwrites a sheet that may hold labels
    lines = [json.loads(line) for line in sheet.read_text(encoding="utf-8").splitlines()]
    assert sorted(line["id"] for line in lines) == ["run-1/q-01", "run-2/q-01"]
    assert all(line["human"] == "" and line["reference"] == "Dokuz üyeden." for line in lines)
    # The keys find "9" in the second answer; the judge reads that it says seven.
    assert judged_run.exit_code == 0, judged_run.output
    assert "judge: correct 0, partial 0, incorrect 1" in judged_run.output
    assert "keys right, judge not: 1" in judged_run.output

    unlabelled = invoke(cli, ["dataset", "calibrate", str(sheet), str(sheet)])
    for line in lines:
        line["human"] = "correct" if line["id"] == "run-1/q-01" else "partial"
    write_jsonl(sheet, lines)
    judged_sheet = invoke(cli, ["dataset", "judge", str(directory), str(sheet), "--model", "judge"])
    calibrated = invoke(
        cli,
        ["dataset", "calibrate", str(sheet), str(tmp_path / "labels.judge-v1-lang-judge.jsonl")],
    )

    assert unlabelled.exit_code == 1
    assert "2 lines have no human label" in unlabelled.output
    assert judged_sheet.exit_code == 0, judged_sheet.output
    assert calibrated.exit_code == 0, calibrated.output
    assert "right or not    agree on 100%, kappa 1.00" in calibrated.output
    assert "three verdicts  agree on 50%" in calibrated.output
    assert "differ: run-2/q-01" in calibrated.output
    assert "not a main metric" in calibrated.output  # two answers are far too few
