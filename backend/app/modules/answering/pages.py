"""Images of the pages that the search found, for models that can see (multimodal mode).

Text extraction loses what a page shows by its layout: which cell of a table belongs to which
row, a chart, a stamp. A vision model reads the page itself. The text of each source is still
given, and quotes are still checked against it.
"""

import io
from collections.abc import Iterator
from dataclasses import replace
from uuid import UUID

import pypdfium2 as pdfium
import structlog

from app.db.repositories.documents import DocumentRepository
from app.modules.answering.context import Source
from app.storage.base import Storage

log = structlog.get_logger()

# Each image costs about as many tokens as a page of text (Claude: width * height / 750), and a
# small local model has a small context. The most relevant pages come first.
MAX_IMAGES = 4
# Claude scales larger images down to this long edge anyway; tables stay readable.
LONG_EDGE = 1280
JPEG_QUALITY = 85
MIME_TYPE = "image/jpeg"


class PageImages:
    def __init__(
        self,
        *,
        storage: Storage,
        documents: DocumentRepository,
        max_images: int = MAX_IMAGES,
        long_edge: int = LONG_EDGE,
    ) -> None:
        self._storage = storage
        self._documents = documents
        self._max = max_images
        self._long_edge = long_edge

    @property
    def max_images(self) -> int:
        return self._max

    def add_to(self, sources: list[Source]) -> list[Source]:
        """The sources with images of their pages, as many as allowed, in the order given."""
        wanted = list(self._pages(sources))
        by_document: dict[UUID, list[int]] = {}
        for document_id, page in wanted:
            by_document.setdefault(document_id, []).append(page)
        images: dict[tuple[UUID, int], bytes] = {}
        for document_id, pages in by_document.items():
            images |= {(document_id, p): data for p, data in self._render(document_id, pages)}
        return [
            replace(
                source,
                page_images={
                    page: images[(source.document_id, page)]
                    for page in range(source.page_start, source.page_end + 1)
                    if (source.document_id, page) in images
                },
            )
            for source in sources
        ]

    def _pages(self, sources: list[Source]) -> Iterator[tuple[UUID, int]]:
        seen: set[tuple[UUID, int]] = set()
        for source in sources:
            for page in range(source.page_start, source.page_end + 1):
                key = (source.document_id, page)
                if key in seen:
                    continue  # two sources from the same page share one image
                if len(seen) == self._max:
                    return
                seen.add(key)
                yield key

    def _render(self, document_id: UUID, pages: list[int]) -> list[tuple[int, bytes]]:
        key = self._documents.storage_key(document_id)
        if key is None:
            return []  # deleted meanwhile: the text is enough
        rendered = []
        try:
            with self._storage.local_path(key) as path, path.open("rb") as file:
                document = pdfium.PdfDocument(file)
                try:
                    for number in pages:
                        if 1 <= number <= len(document):
                            rendered.append((number, self._jpeg(document[number - 1])))
                finally:
                    document.close()
        except (OSError, pdfium.PdfiumError):
            # Without the image the model still has the text; an answer is better than none.
            log.warning("page_image_failed", document_id=str(document_id))
        return rendered

    def _jpeg(self, page: pdfium.PdfPage) -> bytes:
        try:
            scale = self._long_edge / max(page.get_width(), page.get_height())
            bitmap = page.render(scale=scale)
            try:
                image = bitmap.to_pil().convert("RGB")
            finally:
                bitmap.close()
        finally:
            page.close()
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        return buffer.getvalue()
