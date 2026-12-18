import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import httpx2
import pytest
from typer.testing import CliRunner

from app.cli import cli
from app.core.text import quote_in_text
from app.modules.evaluation.dataset import (
    DatasetError,
    SourceDocument,
    load_dataset,
)
from app.modules.evaluation.sources import SourceError, download
from tests.pdfs import text_pdf

REPOSITORY = Path(__file__).parents[3]
PDF = text_pdf(
    "Kişisel veriler ilgili kişinin açık rızası olmaksızın işlenemez.",
    "Kurul, dokuz üyeden oluşur.",
)


def document(**changes: Any) -> dict[str, Any]:
    return {
        "id": "law",
        "title": "A law",
        "language": "tr",
        "url": "https://example.test/law.pdf",
        "sha256": hashlib.sha256(PDF).hexdigest(),
        "pages": 2,
        "license": "Public domain",
        **changes,
    }


def question(**changes: Any) -> dict[str, Any]:
    return {
        "id": "q-01",
        "split": "dev",
        "language": "tr",
        "type": "fact",
        "question": "Kurul kaç üyeden oluşur?",
        "answer": "Dokuz.",
        "answer_format": "number",
        "evidence": [{"document": "law", "page": 2, "quote": "dokuz üyeden oluşur"}],
        "status": "draft",
        **changes,
    }


def unanswerable(**changes: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "type": "unanswerable",
        "answer": None,
        "answer_format": "none",
        "evidence": [],
    }
    return question(**{**fields, **changes})


def write(directory: Path, *questions: dict[str, Any], documents: list[Any] | None = None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    manifest = {"name": "tiny", "version": 1, "description": "For tests."}
    manifest["documents"] = documents if documents is not None else [document()]
    (directory / "documents.json").write_text(json.dumps(manifest), encoding="utf-8")
    lines = [json.dumps(row, ensure_ascii=False) for row in questions]
    (directory / "questions.jsonl").write_text("\n".join(lines), encoding="utf-8")
    return directory


def test_a_valid_dataset_is_loaded(tmp_path: Path) -> None:
    dataset = load_dataset(write(tmp_path, question(), unanswerable(id="q-02")))

    assert [q.id for q in dataset.questions] == ["q-01", "q-02"]
    assert dataset.document("law").pages == 2


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (question(evidence=[]), "need evidence"),
        (unanswerable(evidence=question()["evidence"]), "unanswerable ones have none"),
        (question(answer=None), "no answer"),
        (question(type="multi_page"), "at least two pages"),
        (question(evidence=[{"document": "law", "page": 3, "quote": "dokuz üyeden"}]), "no such"),
        (question(evidence=[{"document": "other", "page": 1, "quote": "dokuz üyeden"}]), "unknown"),
        (question(evidence=[{"document": "law", "page": 1, "quote": "short"}]), "at least 10"),
        (question(answr="typo"), "Extra inputs"),
        (question(answer_keys=["10"]), "does not have the keys"),
        (unanswerable(answer_keys=["9"]), "no answer keys"),
    ],
)
def test_mistakes_in_questions_are_reported(
    tmp_path: Path, row: dict[str, Any], message: str
) -> None:
    with pytest.raises(DatasetError, match=message):
        load_dataset(write(tmp_path, question(id="q-00"), row))


def test_the_line_of_a_broken_question_is_named(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="line 2"):
        load_dataset(write(tmp_path, question(id="q-00"), question(split="train")))


def test_ids_must_be_unique(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="question ids must be unique: q-01"):
        load_dataset(write(tmp_path, question(), question()))
    with pytest.raises(DatasetError, match="document ids must be unique: law"):
        load_dataset(write(tmp_path, documents=[document(), document()]))


@pytest.mark.parametrize(
    ("quote", "page"),
    [
        ("gerekli bilgi", "gerek-\nli bilgi"),  # a word split at the end of a line
        ("well-known fact", "well-\nknown fact"),  # a hyphen that belongs to the word
        ("KİŞİSEL VERİ", "kişisel\n  veri"),  # Turkish capitals and line breaks
        ("ISLAK İMZA", "ıslak imza"),
        ("\u201cquoted\u201d \u2013 text", '"quoted" - text'),  # typographic marks
    ],
)
def test_quotes_match_what_a_reader_sees(quote: str, page: str) -> None:
    assert quote_in_text(quote, page)


def test_quotes_must_really_be_on_the_page() -> None:
    assert not quote_in_text("otuz gün", "altmış gün içinde")
    assert not quote_in_text("ılgili", "ilgili")  # "I" is "ı" in Turkish, "i" is another letter


def source(content: bytes) -> SourceDocument:
    return SourceDocument.model_validate(document(sha256=hashlib.sha256(content).hexdigest()))


def serving(content: bytes, requests: list[httpx2.Request]) -> httpx2.MockTransport:
    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, content=content)

    return httpx2.MockTransport(handle)


def test_a_download_is_checked_and_kept(tmp_path: Path) -> None:
    requests: list[httpx2.Request] = []

    path = download(source(PDF), tmp_path, transport=serving(PDF, requests))
    again = download(source(PDF), tmp_path, transport=serving(PDF, requests))

    assert path == again == tmp_path / "law.pdf"
    assert path.read_bytes() == PDF
    assert len(requests) == 1  # the second time, the file was already there
    assert "DocGauge" in requests[0].headers["User-Agent"]


def test_a_changed_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SourceError, match="has changed"):
        download(source(PDF), tmp_path, transport=serving(PDF + b"%changed", []))
    assert list(tmp_path.iterdir()) == []


def test_a_failed_download_leaves_nothing_behind(tmp_path: Path) -> None:
    transport = httpx2.MockTransport(lambda _: httpx2.Response(404))
    with pytest.raises(SourceError, match="download failed"):
        download(source(PDF), tmp_path, transport=transport)
    assert list(tmp_path.iterdir()) == []


def run_check(directory: Path) -> Any:
    # The PDF is already in the cache, so nothing is downloaded.
    cache = directory.parent / ".cache" / "tiny"
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "law.pdf").write_bytes(PDF)
    return CliRunner().invoke(cli, ["dataset", "check", str(directory)])


def test_check_finds_quotes_on_their_pages(tmp_path: Path) -> None:
    result = run_check(write(tmp_path / "tiny", question(), unanswerable(id="q-02")))

    assert result.exit_code == 0, result.output
    assert "types:     fact 1, unanswerable 1" in result.output
    assert "All quotes were found" in result.output


def test_check_reports_a_quote_on_the_wrong_page(tmp_path: Path) -> None:
    wrong = [{"document": "law", "page": 1, "quote": "dokuz üyeden oluşur"}]

    result = run_check(write(tmp_path / "tiny", question(evidence=wrong)))

    assert result.exit_code == 1
    assert "q-01: not on page 1 of law" in result.output
    assert "1 quotes were not found." in result.output


def test_the_dataset_in_the_repository_is_valid() -> None:
    """Only the structure: checking the quotes needs the PDFs and OCR (see datasets/README.md)."""
    dataset = load_dataset(REPOSITORY / "datasets" / "mini")

    types = Counter(question.type for question in dataset.questions)
    assert len(dataset.questions) == 40
    assert len(dataset.documents) == 5
    assert types["unanswerable"] == 8  # about one in five, as in the plan
    assert {question.language for question in dataset.questions} == {"tr", "en"}
    # Every answerable question can be scored without a judge.
    assert all(q.answer_keys for q in dataset.questions if q.type != "unanswerable")


def test_the_benchmark_dataset_keeps_dev_and_test_apart() -> None:
    """bench: mini's questions, on which the settings were chosen, are all dev; test is new."""
    mini = load_dataset(REPOSITORY / "datasets" / "mini")
    bench = load_dataset(REPOSITORY / "datasets" / "bench")
    splits = Counter(question.split for question in bench.questions)

    assert len(bench.documents) == 15
    assert splits == {"dev": 50, "test": 110}
    assert {q.id for q in mini.questions} <= {q.id for q in bench.questions if q.split == "dev"}
    assert {d.id for d in mini.documents} <= {d.id for d in bench.documents}
    # About one question in five has no answer, in both splits.
    for split in ("dev", "test"):
        part = [q for q in bench.questions if q.split == split]
        assert 0.15 <= sum(q.type == "unanswerable" for q in part) / len(part) <= 0.25
    assert {d.language for d in bench.documents} == {"tr", "en"}
    assert all(q.answer_keys for q in bench.questions if q.type != "unanswerable")


def test_the_cli_can_be_imported_without_settings(tmp_path: Path) -> None:
    """The e2e tests import app.cli on the host, where there is no configuration."""
    environment = {key: value for key, value in os.environ.items() if "DOCGAUGE" not in key}
    environment["PYTHONPATH"] = str(Path(__file__).parents[2])
    result = subprocess.run(
        [sys.executable, "-c", "import app.cli"],
        cwd=tmp_path,  # no .env here
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
