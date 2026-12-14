"""Optional parser that understands headings, tables and reading order. Needs "--extra docling"."""

from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

import structlog

from app.modules.documents.parsers.base import ParsedPage
from app.modules.documents.parsers.ocr import PAGE_TIMEOUT_SECONDS, OcrEngine, TesseractOcr
from app.modules.documents.parsers.pdfium import (
    PdfiumParser,
    clean_pdf_text,
    open_pdf,
    read_page,
)

if TYPE_CHECKING:
    from docling.document_converter import DocumentConverter

log = structlog.get_logger()

MODELS_DIR = Path("/opt/docling-models")  # see the Dockerfile


class DoclingParser:
    """Converts page by page, so that the job lease can be renewed in between.

    A table that continues on the next page therefore becomes two tables.
    """

    name = "docling"
    version = "1"

    def __init__(self, *, max_pages: int, ocr: OcrEngine) -> None:
        self._max_pages = max_pages
        self._fallback = PdfiumParser(max_pages=max_pages, ocr=ocr)

    def count_pages(self, path: Path) -> int:
        with open_pdf(path, max_pages=self._max_pages) as document:
            return len(document)

    def parse(self, path: Path) -> Iterator[ParsedPage]:
        for index in range(self.count_pages(path)):
            # Closed again before Docling starts, because it uses PDFium from other threads.
            with open_pdf(path, max_pages=self._max_pages) as document:
                text, image = read_page(document, index)
            if not text.strip() and image is None:
                yield ParsedPage(index + 1, "")  # blank
                continue
            page = self._convert(path, index + 1, from_ocr=image is not None)
            if page is None:
                with open_pdf(path, max_pages=self._max_pages) as document:
                    page = self._fallback.parse_page(document, index)
            yield page

    def _convert(self, path: Path, page_number: int, *, from_ocr: bool) -> ParsedPage | None:
        """None if Docling could not read the page."""
        from docling.datamodel.base_models import ConversionStatus
        from docling_core.types.doc import SectionHeaderItem, TableItem, TitleItem

        result = _converter(ocr=from_ocr).convert(
            path, page_range=(page_number, page_number), raises_on_error=False
        )
        if result.status != ConversionStatus.SUCCESS:
            log.warning("docling_failed", page=page_number, status=str(result.status))
            return None
        document = result.document
        items = [item for item, _ in document.iterate_items()]
        return ParsedPage(
            page_number,
            clean_pdf_text(
                document.export_to_markdown(
                    page_no=page_number,
                    escape_html=False,
                    escape_underscores=False,
                    image_placeholder="",
                )
            ),
            from_ocr=from_ocr,
            layout={
                "format": "markdown",
                "headings": [
                    {"level": getattr(item, "level", 0), "text": clean_pdf_text(item.text)}
                    for item in items
                    if isinstance(item, SectionHeaderItem | TitleItem)
                ],
                "tables": sum(isinstance(item, TableItem) for item in items),
            },
        )


@lru_cache(maxsize=2)
def _converter(*, ocr: bool) -> "DocumentConverter":
    """Loading the models takes seconds and about 2 GB, so each process does it once."""
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TesseractCliOcrOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(
        artifacts_path=MODELS_DIR,
        do_table_structure=True,
        do_ocr=ocr,
        ocr_options=TesseractCliOcrOptions(
            lang=TesseractOcr.languages.split("+"), force_full_page_ocr=True
        ),
        document_timeout=PAGE_TIMEOUT_SECONDS,
    )
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
    )
