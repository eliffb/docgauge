"""Answer keys, numbers in two languages, bootstrap intervals and comparing reports."""

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from app.cli import cli
from app.modules.evaluation.answers import check_answer
from app.modules.evaluation.correctness import lower, missing_keys, parse_digits, tokens
from app.modules.evaluation.dataset import Dataset, Evidence, Question, SourceDocument
from app.modules.evaluation.reports import ReportError, compare, score_report
from app.modules.evaluation.stats import interval, paired


@pytest.mark.parametrize(
    ("text", "language", "expected"),
    [
        ("IĞDIR", "tr", "ığdır"),
        ("İzmir", "tr", "izmir"),
        ("IRAN", "en", "iran"),
    ],
)
def test_turkish_capitals_are_lowered_as_in_turkish(
    text: str, language: Any, expected: str
) -> None:
    assert lower(text, language) == expected


@pytest.mark.parametrize(
    ("token", "language", "value"),
    [
        ("15.000", "tr", "15000"),
        ("15,000", "en", "15000"),
        ("2,5", "tr", "2.5"),
        ("2.5", "tr", "2.5"),  # written the English way in a Turkish answer
        ("1.000.000", "tr", "1000000"),
        ("1,234.56", "en", "1234.56"),
        ("1.234,56", "tr", "1234.56"),
        ("36", "tr", "36"),
    ],
)
def test_digits_are_read_as_the_language_writes_them(token: str, language: Any, value: str) -> None:
    assert format(parse_digits(token, language).normalize(), "f") == value


@pytest.mark.parametrize(
    ("text", "language", "expected"),
    [
        ("On dört gün", "tr", ["#14", "gun"]),
        ("yüz doksan beş kadro", "tr", ["#195", "kadro"]),
        ("bin dokuz yüz seksen yedi", "tr", ["#1987"]),
        ("15 bin lira", "tr", ["#15000", "lira"]),
        ("yüzde birini, ikisi", "tr", ["yuzde", "#1", "#2"]),
        ("iki üç", "tr", ["#2", "#3"]),
        ("ona onu onarım", "tr", ["ona", "onu", "onarim"]),
        ("one hundred and five, thirty-six", "en", ["#105", "#36"]),
        ("six months on time", "en", ["#6", "months", "on", "time"]),
        ("RS.MA-05", "en", ["rs", "ma", "#5"]),
        ("zekâ, müdürü", "tr", ["zeka", "muduru"]),
    ],
)
def test_numbers_become_values_and_words_lose_their_accents(
    text: str, language: Any, expected: list[str]
) -> None:
    assert tokens(text, language) == expected


def test_a_key_is_a_stem_and_may_have_alternatives() -> None:
    keys = ["30", "onar", "değiş|misl", "eylem plan|action plan"]

    assert (
        missing_keys(keys, "En geç otuz gün; onarılması, değiştirilmesi, eylem planı.", "tr") == []
    )
    assert missing_keys(keys, "30 days, repair, replace, an action plan", "en") == [
        "onar",
        "değiş|misl",
    ]
    # Words in a phrase must follow each other.
    assert missing_keys(["action plan"], "a plan of action", "en") == ["action plan"]


def test_numbers_match_only_the_same_value() -> None:
    assert missing_keys(["15000"], "25.000 Türk lirası", "tr") == ["15000"]
    assert missing_keys(["2.5"], "2,50 YTL", "tr") == []
    assert missing_keys(["1"], "10 gün", "tr") == ["1"]


def kurul(**changes: Any) -> Question:
    fields: dict[str, Any] = {
        "id": "q-01",
        "split": "dev",
        "language": "tr",
        "type": "fact",
        "question": "Kurul kaç üyeden oluşur?",
        "answer": "Dokuz üyeden.",
        "answer_format": "number",
        "answer_keys": ["9"],
        "evidence": [Evidence(document="law", page=2, quote="Kurul, dokuz üyeden oluşur.")],
        "status": "draft",
    }
    return Question(**(fields | changes))


def test_an_answer_is_checked_without_its_source_markers() -> None:
    one = kurul(answer="Bir.", answer_keys=["1"])

    assert check_answer(kurul(), True, "Kurul dokuz üyeden oluşur [S1].") == (True, [])
    assert check_answer(kurul(), True, "Yedi üye [S9].") == (False, ["9"])
    assert check_answer(one, True, "Hiçbiri [S1].") == (False, ["1"])  # not the 1 of S1
    assert check_answer(kurul(), False, "") == (False, ["9"])
    assert check_answer(kurul(answer_keys=[]), True, "Dokuz.") == (None, [])


def test_the_interval_is_repeatable_and_holds_the_share() -> None:
    outcomes = [1.0] * 20 + [0.0] * 20

    low, high = interval(outcomes)

    assert interval(outcomes) == (low, high)  # fixed seed
    assert 0.3 < low < 0.5 < high < 0.7
    assert interval([1.0, 1.0, 1.0]) == (1.0, 1.0)


def test_a_difference_is_decided_only_when_the_interval_leaves_zero() -> None:
    many = paired([0.0] * 30 + [1.0] * 10, [1.0] * 30 + [1.0] * 10)
    one = paired([0.0] + [1.0] * 39, [1.0] * 40)

    assert many.mean == pytest.approx(0.75)
    assert many.decided
    assert (many.better, many.worse) == (30, 0)
    assert one.better == 1
    assert not one.decided  # one question in forty can be chance


DATASET = Dataset(
    name="tiny",
    version=1,
    description="For tests.",
    documents=[
        SourceDocument(
            id="law",
            title="A law",
            language="tr",
            url="https://example.test/law.pdf",
            sha256="0" * 64,
            pages=2,
            license="Public domain",
        )
    ],
    questions=[
        kurul(),
        kurul(
            id="q-02",
            type="unanswerable",
            answer=None,
            answer_format="none",
            answer_keys=[],
            evidence=[],
        ),
    ],
)


def report(text: str, *, grounded: bool, abstained: bool) -> dict[str, Any]:
    return {
        "summary": {},
        "questions": [
            {"id": "q-01", "found": bool(text), "text": text, "grounded": grounded},
            {"id": "q-02", "found": not abstained, "text": "", "grounded": None},
        ],
    }


def test_a_saved_report_is_scored_again() -> None:
    scored = score_report(report("Dokuz üye [S1].", grounded=False, abstained=True), DATASET)

    assert [(s.correct, s.grounded, s.supported, s.abstained) for s in scored] == [
        (True, False, False, None),
        (None, None, None, True),
    ]
    with pytest.raises(ReportError, match="not a report"):
        score_report({"variants": []}, DATASET)


def test_two_reports_are_compared_on_their_common_questions() -> None:
    first = score_report(report("Yedi.", grounded=False, abstained=True), DATASET)
    second = score_report(report("Dokuz.", grounded=True, abstained=False), DATASET)

    correct = compare(first, second, "correct")
    abstained = compare(first, second, "abstained")

    assert correct is not None
    assert (correct.first.value, correct.second.value) == (0.0, 1.0)
    assert correct.difference.better == 1
    assert abstained is not None
    assert abstained.difference.worse == 1


def test_score_and_compare_commands(tmp_path: Path) -> None:
    directory = tmp_path / "tiny"
    directory.mkdir()
    manifest = DATASET.model_dump(mode="json", exclude={"questions"})
    (directory / "documents.json").write_text(json.dumps(manifest), encoding="utf-8")
    (directory / "questions.jsonl").write_text(
        "\n".join(q.model_dump_json() for q in DATASET.questions), encoding="utf-8"
    )
    first, second = tmp_path / "a.json", tmp_path / "b.json"
    first.write_text(json.dumps(report("Yedi.", grounded=False, abstained=True)), "utf-8")
    second.write_text(json.dumps(report("Dokuz.", grounded=True, abstained=True)), "utf-8")

    scored = CliRunner().invoke(cli, ["dataset", "score", str(directory), str(first)])
    compared = CliRunner().invoke(
        cli, ["dataset", "compare", str(directory), str(first), str(second)]
    )

    assert scored.exit_code == 0, scored.output
    assert "q-01: without 9" in scored.output
    assert "correct    0% (0-0), 1 questions" in scored.output
    assert compared.exit_code == 0, compared.output
    assert "correct      0% -> 100%  difference +100 points" in compared.output
