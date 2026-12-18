import io
from typing import Any, cast
from uuid import UUID, uuid4

from PIL import Image

from app.modules.answering.context import Source
from app.modules.answering.pages import PageImages
from app.storage.filesystem import FilesystemStorage
from tests.pdfs import text_pdf


class Documents:
    def __init__(self, keys: dict[UUID, str]) -> None:
        self._keys = keys

    def storage_key(self, document_id: UUID) -> str | None:
        return self._keys.get(document_id)


def source(label: str, document_id: UUID, first: int, last: int) -> Source:
    return Source(label, uuid4(), document_id, "a.pdf", first, last, "text")


def test_found_pages_become_images_in_the_order_of_the_sources(tmp_path: Any) -> None:
    storage = FilesystemStorage(tmp_path)
    storage.put("a.pdf", io.BytesIO(text_pdf("one", "two", "three", "four")))
    document, missing = uuid4(), uuid4()
    pages = PageImages(
        storage=storage,
        documents=cast(Any, Documents({document: "a.pdf"})),
        max_images=3,
        long_edge=400,
    )

    sources = pages.add_to(
        [
            source("S1", document, 3, 3),
            source("S2", missing, 1, 1),  # deleted meanwhile: no image, no error
            source("S3", document, 3, 4),  # page 3 again: one image is enough
            source("S4", document, 1, 2),  # page 2 is one too many
        ]
    )

    assert [sorted(s.page_images) for s in sources] == [[3], [], [3, 4], []]
    image = Image.open(io.BytesIO(sources[0].page_images[3]))
    assert image.format == "JPEG"
    assert max(image.size) == 400
