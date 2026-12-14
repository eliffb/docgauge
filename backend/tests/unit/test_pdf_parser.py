import subprocess
from io import BytesIO
from pathlib import Path

import pytest
from reportlab.pdfgen.canvas import Canvas

from app.modules.documents.parsers.base import ParseError
from app.modules.documents.parsers.ocr import GrayImage, TesseractOcr
from app.modules.documents.parsers.pdfium import MAX_PIXELS, PdfiumParser, clean_pdf_text
from tests.pdfs import CORRUPTED_PDF, scanned_pdf, text_pdf


class FakeOcr:
    """Remembers the images it got and always reads the same text."""

    def __init__(self, text: str = "read by ocr") -> None:
        self.text = text
        self.images: list[GrayImage] = []

    def read(self, image: GrayImage, *, dpi: int) -> str:
        self.images.append(image)
        return self.text


@pytest.fixture
def ocr() -> FakeOcr:
    return FakeOcr()


@pytest.fixture
def parser(ocr: FakeOcr) -> PdfiumParser:
    return PdfiumParser(max_pages=5, ocr=ocr)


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


def test_only_pages_without_text_are_read_with_ocr(
    parser: PdfiumParser, ocr: FakeOcr, tmp_path: Path
) -> None:
    pages = list(parser.parse(write(tmp_path, text_pdf("Short title", "", "Text"))))
    assert [page.extraction_method for page in pages] == ["native", "none", "native"]
    assert ocr.images == []  # a blank page has nothing to read

    (scan,) = parser.parse(write(tmp_path, scanned_pdf("Merhaba")))
    assert (scan.text, scan.extraction_method) == ("read by ocr", "ocr")
    (image,) = ocr.images
    assert (image.width, image.height) == (2481, 3508)  # A4 at 300 DPI
    assert len(image.pixels) == image.width * image.height


def test_scan_with_a_stamped_page_number(
    parser: PdfiumParser, ocr: FakeOcr, tmp_path: Path
) -> None:
    path = write(tmp_path, scanned_pdf("Merhaba", stamp="17"))
    (page,) = parser.parse(path)
    assert page.extraction_method == "ocr"

    ocr.text = ""  # OCR finds nothing: the native text is better than nothing
    (page,) = parser.parse(path)
    assert (page.text.strip(), page.extraction_method) == ("17", "native")


def test_huge_page_is_rendered_within_the_pixel_limit(
    parser: PdfiumParser, ocr: FakeOcr, tmp_path: Path
) -> None:
    buffer = BytesIO()
    canvas = Canvas(buffer, pagesize=(14400, 14400))  # 200 x 200 inches
    canvas.rect(1000, 1000, 5000, 5000, fill=1)
    canvas.save()

    list(parser.parse(write(tmp_path, buffer.getvalue())))

    (image,) = ocr.images
    assert image.width * image.height <= MAX_PIXELS * 1.01


def test_page_that_takes_too_long_stays_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    def too_slow(*_: object, **__: object) -> None:
        raise subprocess.TimeoutExpired("tesseract", 60)

    monkeypatch.setattr(subprocess, "run", too_slow)

    assert TesseractOcr().read(GrayImage(1, 1, b"x"), dpi=300) == ""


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


def test_clean_pdf_text() -> None:
    assert clean_pdf_text("a\x00b\r\nc\rd\te") == "ab\nc\nd\te"
    assert clean_pdf_text("docu\ufffe\r\nment") == "docu-\nment"
    assert clean_pdf_text("s\u0327") == "ş"
