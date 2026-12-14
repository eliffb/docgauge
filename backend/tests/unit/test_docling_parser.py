"""How pages are routed. Docling itself only runs in its Docker image, see e2e/test_docling.py."""

from pathlib import Path

import pytest

from app.config import get_settings
from app.modules.documents.config import config_hash
from app.modules.documents.parsers.base import ParsedPage, ParseError
from app.modules.documents.parsers.docling import DoclingParser
from app.modules.documents.parsers.ocr import GrayImage
from tests.pdfs import CORRUPTED_PDF, scanned_pdf, text_pdf


class FakeOcr:
    def read(self, image: GrayImage, *, dpi: int) -> str:
        return "read by tesseract"


class FakeDocling(DoclingParser):
    def __init__(self, *, works: bool = True) -> None:
        super().__init__(max_pages=5, ocr=FakeOcr())
        self._works = works

    def _convert(self, path: Path, page_number: int, *, from_ocr: bool) -> ParsedPage | None:
        return ParsedPage(page_number, "# Markdown", from_ocr=from_ocr) if self._works else None


def parse(parser: DoclingParser, tmp_path: Path, content: bytes) -> list[tuple[str, str]]:
    path = tmp_path / "file.pdf"
    path.write_bytes(content)
    return [(page.text.strip(), page.extraction_method) for page in parser.parse(path)]


def test_docling_reads_every_page_that_is_not_blank(tmp_path: Path) -> None:
    parser = FakeDocling()

    assert parse(parser, tmp_path, text_pdf("Some text", "")) == [
        ("# Markdown", "native"),
        ("", "none"),
    ]
    assert parse(parser, tmp_path, scanned_pdf("Scan")) == [("# Markdown", "ocr")]


def test_page_that_docling_cannot_read_is_not_lost(tmp_path: Path) -> None:
    parser = FakeDocling(works=False)

    assert parse(parser, tmp_path, text_pdf("Some text")) == [("Some text", "native")]
    assert parse(parser, tmp_path, scanned_pdf("Scan")) == [("read by tesseract", "ocr")]


def test_bad_files_are_refused_before_docling_sees_them(tmp_path: Path) -> None:
    with pytest.raises(ParseError, match="damaged"):
        parse(FakeDocling(), tmp_path, CORRUPTED_PDF)


def test_another_parser_gives_another_config_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    before = config_hash()
    monkeypatch.setattr(get_settings(), "parser", "docling")
    assert config_hash() != before
