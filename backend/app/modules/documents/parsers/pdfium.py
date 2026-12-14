import math
import re
import unicodedata
from collections.abc import Iterator
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from app.modules.documents.parsers.base import ParsedPage, ParseError
from app.modules.documents.parsers.ocr import GrayImage, OcrEngine

# PDFium marks a hyphen at the end of a line with one of these instead of "-".
_LINE_END_HYPHEN = re.compile(r"[\x02￾]")
# PostgreSQL text cannot hold NUL, and other control characters only add noise.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f￿]")


# A page with an image and less text than this may be a scan with only a stamped page number.
OCR_BELOW_CHARS = 20
OCR_DPI = 300
# A PDF page can claim to be 200 inches wide. A3 at 300 DPI has 17 million pixels.
MAX_PIXELS = 40_000_000
POINTS_PER_INCH = 72


def clean_text(raw: str) -> str:
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = _LINE_END_HYPHEN.sub("-", text)
    text = _CONTROL.sub("", text)
    # One form for letters such as "ş", which a PDF may store as "s" plus a cedilla.
    return unicodedata.normalize("NFC", text)


class PdfiumParser:
    """PDFium is not thread-safe: use one process per document, never threads."""

    name = "pdfium"
    version = "2"

    def __init__(self, *, max_pages: int, ocr: OcrEngine) -> None:
        self._max_pages = max_pages
        self._ocr = ocr

    def parse(self, path: Path) -> Iterator[ParsedPage]:
        # Opened here so that a missing file is not mistaken for a damaged PDF.
        with path.open("rb") as file:
            try:
                document = pdfium.PdfDocument(file)
            except pdfium.PdfiumError as exc:
                if exc.err_code == pdfium_c.FPDF_ERR_PASSWORD:
                    raise ParseError(
                        "pdf_encrypted", "The PDF is protected with a password."
                    ) from exc
                raise ParseError("pdf_corrupted", "The PDF is damaged and cannot be read.") from exc

            try:
                page_count = len(document)
                if page_count == 0:
                    raise ParseError("pdf_corrupted", "The PDF has no pages.")
                if page_count > self._max_pages:
                    raise ParseError(
                        "pdf_too_many_pages",
                        f"The PDF has {page_count} pages; the limit is {self._max_pages}.",
                    )
                for index in range(page_count):
                    yield self._parse_page(document, index)
            finally:
                document.close()

    def _parse_page(self, document: pdfium.PdfDocument, index: int) -> ParsedPage:
        try:
            page = document[index]
            try:
                text = _native_text(page)
                image = _render(page) if _needs_ocr(page, text) else None
            finally:
                page.close()
        except pdfium.PdfiumError as exc:
            raise ParseError("pdf_corrupted", f"Page {index + 1} cannot be read.") from exc

        if image is not None and not image.is_blank:
            ocr_text = clean_text(self._ocr.read(image, dpi=OCR_DPI))
            if len(ocr_text.strip()) > len(text.strip()):
                return ParsedPage(index + 1, ocr_text, from_ocr=True)
        return ParsedPage(index + 1, text)


def _native_text(page: pdfium.PdfPage) -> str:
    text_page = page.get_textpage()
    try:
        return clean_text(text_page.get_text_bounded())
    finally:
        text_page.close()


def _needs_ocr(page: pdfium.PdfPage, text: str) -> bool:
    length = len(text.strip())
    if length == 0:
        return True
    # A short page without an image, such as a title page, is simply short.
    return length < OCR_BELOW_CHARS and any(page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]))


def _render(page: pdfium.PdfPage) -> GrayImage:
    scale = OCR_DPI / POINTS_PER_INCH
    pixels = page.get_width() * page.get_height() * scale**2
    if pixels > MAX_PIXELS:
        scale *= math.sqrt(MAX_PIXELS / pixels)
    bitmap = page.render(scale=scale, grayscale=True)
    try:
        width, height, stride = bitmap.width, bitmap.height, bitmap.stride
        raw = bytes(bitmap.buffer)
    finally:
        bitmap.close()
    # PDFium pads each row to a multiple of four bytes.
    rows = (raw[start : start + width] for start in range(0, height * stride, stride))
    return GrayImage(width, height, b"".join(rows))
