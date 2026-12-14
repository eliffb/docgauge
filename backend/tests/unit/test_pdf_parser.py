from pathlib import Path

import pytest

from app.modules.documents.parsers.base import ParseError
from app.modules.documents.parsers.pdfium import PdfiumParser, clean_text
from tests.pdfs import CORRUPTED_PDF, scanned_pdf, text_pdf


@pytest.fixture
def parser() -> PdfiumParser:
    return PdfiumParser(max_pages=5)


def write(tmp_path: Path, content: bytes) -> Path:
    path = tmp_path / "file.pdf"
    path.write_bytes(content)
    return path


def test_extracts_turkish_text_page_by_page(parser: PdfiumParser, tmp_path: Path) -> None:
    turkish = "Yıllık gelir: 1.234,56 TL\nİğne, şöför, çağrı, ÜĞİŞÇÖ"
    pages = list(parser.parse(write(tmp_path, text_pdf(turkish, "Second page"))))

    assert [page.page_number for page in pages] == [1, 2]
    assert pages[0].text.strip() == turkish
    assert pages[1].text.strip() == "Second page"


def test_blank_and_scanned_pages_are_marked_empty(parser: PdfiumParser, tmp_path: Path) -> None:
    pages = list(parser.parse(write(tmp_path, text_pdf("Text", "", "Text"))))
    assert [page.is_empty for page in pages] == [False, True, False]

    (scan,) = parser.parse(write(tmp_path, scanned_pdf()))
    assert scan.is_empty


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (CORRUPTED_PDF, "pdf_corrupted"),
        (text_pdf("Secret", password="pw"), "pdf_encrypted"),
        (text_pdf(*["x"] * 6), "pdf_too_many_pages"),
    ],
    ids=["corrupted", "encrypted", "too-many-pages"],
)
def test_unreadable_files_have_a_specific_code(
    parser: PdfiumParser, tmp_path: Path, content: bytes, code: str
) -> None:
    with pytest.raises(ParseError) as error:
        list(parser.parse(write(tmp_path, content)))

    assert error.value.code == code


def test_missing_file_is_not_reported_as_a_bad_pdf(parser: PdfiumParser, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        list(parser.parse(tmp_path / "missing.pdf"))


def test_clean_text() -> None:
    assert clean_text("a\x00b\r\nc\rd\te") == "ab\nc\nd\te"
    assert clean_text("docu\ufffe\r\nment") == "docu-\nment"
    assert clean_text("s\u0327") == "ş"
