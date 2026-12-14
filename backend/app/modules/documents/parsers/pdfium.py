import re
import unicodedata
from collections.abc import Iterator
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from app.modules.documents.parsers.base import ParsedPage, ParseError

# PDFium marks a hyphen at the end of a line with one of these instead of "-".
_LINE_END_HYPHEN = re.compile(r"[\x02￾]")
# PostgreSQL text cannot hold NUL, and other control characters only add noise.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f￿]")


def clean_text(raw: str) -> str:
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = _LINE_END_HYPHEN.sub("-", text)
    text = _CONTROL.sub("", text)
    # One form for letters such as "ş", which a PDF may store as "s" plus a cedilla.
    return unicodedata.normalize("NFC", text)


class PdfiumParser:
    """PDFium is not thread-safe: use one process per document, never threads."""

    name = "pdfium"
    version = "1"

    def __init__(self, *, max_pages: int) -> None:
        self._max_pages = max_pages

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
                    yield ParsedPage(index + 1, self._page_text(document, index))
            finally:
                document.close()

    @staticmethod
    def _page_text(document: pdfium.PdfDocument, index: int) -> str:
        try:
            page = document[index]
            try:
                text_page = page.get_textpage()
                try:
                    return clean_text(text_page.get_text_bounded())
                finally:
                    text_page.close()
            finally:
                page.close()
        except pdfium.PdfiumError as exc:
            raise ParseError("pdf_corrupted", f"Page {index + 1} cannot be read.") from exc
