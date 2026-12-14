"""Splits page texts into the pieces that search will find."""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Literal

from app.modules.documents.parsers.base import ParsedPage

NAME = "sections"
VERSION = "1"  # raise it whenever the output changes for the same input

# About 400 and 60 tokens: bge-m3 needs one token for 3.2 characters of Turkish prose.
# Numbers are denser (1.7), but even a chunk full of them is far below the model's limit of 8192.
MAX_CHARS = 1300
OVERLAP_CHARS = 200
# A heading starts a new chunk only if the current one has at least this much text. Otherwise
# every one-line section would become a chunk that says almost nothing.
MIN_CHARS = 400

_HEADING = re.compile(r"(#{1,6})\s+(\S.*)")
_MAX_HEADING_CHARS = 200  # anything longer is a paragraph that the parser took for a heading
_TABLE_RULE = re.compile(r"\|(?:\s*:?-+:?\s*\|)+")
_BLANK_LINES = re.compile(r"\n\s*\n")
# The end of a sentence, or a line break before a list item. A wrong guess ("Dr. Ayşe") only
# allows a cut in a slightly worse place.
_SENTENCE_END = re.compile(
    r"(?:(?<=[.!?…])|(?<=[.!?…][\"”’»)]))\s+(?=[^\sa-zçğıöşü])|\n(?=\s*(?:[-*•]|\d+[.)])\s)"
)
_SPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class Chunk:
    content: str
    # The headings above the first line of the content, outermost first.
    heading_path: tuple[str, ...]
    page_start: int
    page_end: int


@dataclass(frozen=True)
class _Piece:
    """The smallest unit that is never cut. At most MAX_CHARS long."""

    text: str
    kind: Literal["heading", "text", "table"]
    page: int
    separator: str  # between this piece and the one before it
    heading_path: tuple[str, ...]


def chunk_pages(pages: Iterable[ParsedPage]) -> list[Chunk]:
    """Chunks in reading order. They end with a sentence where possible and may span pages."""
    chunks: list[Chunk] = []
    current: list[_Piece] = []
    for piece in _pieces(pages):
        full = _length([*current, piece]) > MAX_CHARS
        new_section = piece.kind == "heading" and _length(current) >= MIN_CHARS
        if current and (full or new_section):
            finished, current = _close(current, piece, overlap=not new_section)
            chunks.append(_to_chunk(finished))
        current.append(piece)
    if current:
        chunks.append(_to_chunk(current))
    return chunks


def _close(
    current: list[_Piece], following: _Piece, *, overlap: bool
) -> tuple[list[_Piece], list[_Piece]]:
    """The finished chunk, and the pieces with which the next one starts."""
    end = len(current)
    while end and current[end - 1].kind == "heading":
        end -= 1
    headings = current[end:]
    if headings and end and _length([*headings, following]) <= MAX_CHARS:
        return current[:end], headings  # a heading belongs to the text below it
    if not overlap:
        return current, []

    start = len(current)
    while start and current[start - 1].kind == "text":
        if _length(current[start - 1 :]) > OVERLAP_CHARS:
            break
        start -= 1
    repeated = current[start:]
    if _length([*repeated, following]) > MAX_CHARS:
        repeated = []
    return current, repeated


def _join(pieces: list[_Piece]) -> str:
    return "".join(
        piece.text if index == 0 else piece.separator + piece.text
        for index, piece in enumerate(pieces)
    )


def _length(pieces: list[_Piece]) -> int:
    return len(_join(pieces))


def _to_chunk(pieces: list[_Piece]) -> Chunk:
    return Chunk(
        content=_join(pieces),
        heading_path=pieces[0].heading_path,
        page_start=pieces[0].page,
        page_end=pieces[-1].page,
    )


def _pieces(pages: Iterable[ParsedPage]) -> Iterator[_Piece]:
    open_headings: list[tuple[int, str]] = []  # (level, text)
    for page in pages:
        markdown = page.layout.get("format") == "markdown"
        for kind, block in _blocks(page.text, markdown=markdown):
            path = tuple(text for _, text in open_headings)
            if kind == "heading" and (match := _HEADING.fullmatch(block)):
                level, title = len(match[1]), match[2].strip()
                open_headings = [item for item in open_headings if item[0] < level]
                path = tuple(text for _, text in open_headings)
                open_headings.append((level, title))
                yield _Piece(block, kind, page.page_number, "\n\n", path)
                continue
            parts = _split_table(block) if kind == "table" else _split_text(block)
            for separator, text in parts:
                yield _Piece(text, kind, page.page_number, separator, path)


def _blocks(
    text: str, *, markdown: bool
) -> Iterator[tuple[Literal["heading", "text", "table"], str]]:
    """Paragraphs, and for Markdown also headings and whole tables."""
    for paragraph in _BLANK_LINES.split(text):
        if not markdown:
            if paragraph.strip():
                yield "text", paragraph.strip()
            continue
        lines: list[str] = []
        lines_kind: Literal["heading", "text", "table"] = "text"
        for line in paragraph.splitlines():
            stripped = line.strip()
            kind: Literal["heading", "text", "table"] = "text"
            if stripped.startswith("|"):
                kind = "table"
            elif _HEADING.fullmatch(stripped) and len(stripped) <= _MAX_HEADING_CHARS:
                kind = "heading"
            if lines and (kind != lines_kind or kind == "heading"):
                yield lines_kind, "\n".join(lines).strip()
                lines = []
            lines_kind = kind
            if stripped:
                lines.append(line.rstrip())
        if lines:
            yield lines_kind, "\n".join(lines).strip()


def _split_text(text: str) -> Iterator[tuple[str, str]]:
    """(separator, sentence) pairs. The separator before the first one is a blank line."""
    separator, start = "\n\n", 0
    for match in _SENTENCE_END.finditer(text):
        yield from _limit(separator, text[start : match.start()])
        separator, start = match[0], match.end()
    yield from _limit(separator, text[start:])


def _limit(separator: str, text: str) -> Iterator[tuple[str, str]]:
    """Cuts text without sentences, such as an index, between words or else anywhere."""
    while len(text) > MAX_CHARS:
        spaces = list(_SPACE.finditer(text, 1, MAX_CHARS + 1))
        if spaces:
            end, start, space = spaces[-1].start(), spaces[-1].end(), spaces[-1][0]
        else:
            end, start, space = MAX_CHARS, MAX_CHARS, ""
        yield separator, text[:end]
        separator, text = space, text[start:]
    if text:
        yield separator, text


def _split_table(table: str) -> Iterator[tuple[str, str]]:
    """The whole table if it fits. Otherwise parts that all repeat the header."""
    rows = [_compact_row(row) for row in table.splitlines()]
    if len("\n".join(rows)) <= MAX_CHARS:
        yield "\n\n", "\n".join(rows)
        return

    has_header = len(rows) > 2 and _TABLE_RULE.fullmatch(rows[1]) is not None
    header = "\n".join(rows[:2]) + "\n" if has_header else ""
    if len(header) > MAX_CHARS // 2:
        header, has_header = "", False  # repeating it would leave no room for the rows
    part = ""
    for row in rows[2:] if has_header else rows:
        if part and len(header) + len(part) + 1 + len(row) > MAX_CHARS:
            yield "\n\n", header + part
            part = ""
        if len(header) + len(row) > MAX_CHARS:
            yield from _limit("\n\n", header + row)
            continue
        part = f"{part}\n{row}" if part else row
    if part:
        yield "\n\n", header + part


def _compact_row(row: str) -> str:
    """Without the spaces and dashes that only align the columns."""
    row = _SPACE.sub(" ", row.strip())
    return re.sub(r"-{3,}", "---", row) if _TABLE_RULE.fullmatch(row) else row
