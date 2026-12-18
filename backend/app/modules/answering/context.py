"""The found chunks as numbered sources. The model sees S1, S2, never an id."""

from dataclasses import dataclass, field
from uuid import UUID

from app.core.text import with_headings
from app.db.repositories.search import FoundChunk


@dataclass(frozen=True)
class Source:
    label: str  # S1, S2, ...
    chunk_id: UUID
    document_id: UUID
    filename: str
    page_start: int
    page_end: int
    text: str  # exactly what the model reads, headings included
    # Texts of the pages it spans, to find the page of a quote. Only for chunks of several pages.
    page_texts: dict[int, str] = field(default_factory=dict)
    # JPEG images of its pages, in multimodal mode only. See answering/pages.py.
    page_images: dict[int, bytes] = field(default_factory=dict, repr=False)

    @property
    def pages(self) -> str:
        if self.page_start == self.page_end:
            return str(self.page_start)
        return f"{self.page_start}-{self.page_end}"


def number_sources(chunks: list[FoundChunk]) -> list[Source]:
    return [
        Source(
            label=f"S{number}",
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            filename=chunk.filename,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            text=with_headings(chunk.heading_path, chunk.content),
        )
        for number, chunk in enumerate(chunks, start=1)
    ]


def format_sources(sources: list[Source]) -> str:
    return "\n\n".join(
        f'<source id="{source.label}" document="{_attribute(source.filename)}" '
        f'pages="{source.pages}">\n{_inside(source.text)}\n</source>'
        for source in sources
    )


def _attribute(value: str) -> str:
    return value.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


def _inside(text: str) -> str:
    # A document must not be able to end its source and write text that looks like ours.
    return text.replace("</source", "<\\/source").replace("<source", "<\\source")
