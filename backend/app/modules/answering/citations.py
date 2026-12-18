"""Reads the sources out of an answer and checks each against what the model was given.

A verified quote is really in the source. That does not prove it supports the answer: the
evaluation in M4 measures that.
"""

import re
from dataclasses import dataclass
from typing import Literal

from app.core.text import normalize_for_match, quote_in_text
from app.modules.answering.context import Source

NOT_FOUND = "NOT_FOUND"
# Shorter quotes are found almost anywhere ("the", "12"), so they would prove nothing.
MIN_QUOTE_CHARS = 8
# A verified quote of fewer words that is not a sentence is often a heading or a table cell
# ("Tools Purpose"): it is in the source, but it hardly supports a statement. Shown as weak
# evidence, as are quotes in capitals, which are headings ("SECTION 3 DEFINITIONS").
WEAK_QUOTE_WORDS = 5
_SENTENCE_END = ".!?;:"

# [S1], [S1, S3], [S1][S2]
_MARKER = re.compile(r"\[\s*(S\d+(?:\s*[,;]\s*S\d+)*)\s*\]", re.IGNORECASE)
SEPARATOR = re.compile(r"^\s*(?:-{3,}|_{3,}|\*{3,})\s*$", re.MULTILINE)
# [S2] "quote", also with a colon or dash, typographic or no quote marks.
QUOTE_LINE = re.compile(
    r"^\s*[-*]?\s*\[\s*(S\d+)\s*\]\s*[:\-\u2013]?\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE
)
_QUOTE_MARKS = "\"'\u201c\u201d\u201e\u2018\u2019\u00ab\u00bb"

Problem = Literal["unknown_source", "no_quote", "quote_too_short", "quote_not_found"]


@dataclass(frozen=True)
class Citation:
    label: str
    quote: str | None
    source: Source | None  # None: the model named a source that it was not given
    problem: Problem | None
    page: int | None  # where the quote is; the first page of the source if it cannot tell
    # Set when the quote is not in the source the model named but in another one it was given:
    # the label of that one. source is then that source.
    found_in: str | None = None

    @property
    def verified(self) -> bool:
        return self.problem is None

    @property
    def weak(self) -> bool:
        """Verified, but a heading rather than a statement that supports the answer."""
        if not self.verified or not self.quote:
            return False
        quote = self.quote.strip()
        letters = [char for char in quote if char.isalpha()]
        capitals = len(letters) >= 8 and all(char.isupper() for char in letters)
        short = len(quote.split()) < WEAK_QUOTE_WORDS and quote[-1] not in _SENTENCE_END
        return capitals or short


@dataclass(frozen=True)
class ParsedAnswer:
    text: str  # the answer without the quote lines, with its [S1] markers
    found: bool  # False: the model said that the sources do not answer the question
    citations: list[Citation]


def parse_answer(output: str, sources: list[Source]) -> ParsedAnswer:
    output = output.strip()
    if output.upper().startswith(NOT_FOUND):
        return ParsedAnswer(text="", found=False, citations=[])
    text, quotes = _split(output)
    by_label = {source.label: source for source in sources}
    used = [label.upper() for group in _MARKER.findall(text) for label in re.split(r"[,;]", group)]
    labels = list(dict.fromkeys([label.strip() for label in used] + list(quotes)))
    return ParsedAnswer(
        text=text,
        found=True,
        citations=[
            _check(label, quotes.get(label), by_label.get(label), sources) for label in labels
        ],
    )


def _split(output: str) -> tuple[str, dict[str, str]]:
    """The answer, and the quote of each source after the separator line."""
    parts = SEPARATOR.split(output, maxsplit=1)
    if len(parts) == 2:
        text, tail = parts
    else:
        # No separator: quote lines are the lines at the end that start with a source.
        lines = output.splitlines()
        cut = len(lines)
        while cut > 0 and (QUOTE_LINE.match(lines[cut - 1]) or not lines[cut - 1].strip()):
            cut -= 1
        text, tail = "\n".join(lines[:cut]), "\n".join(lines[cut:])
        if not text.strip():  # the whole answer is quote lines: keep it as the answer
            text = tail
    quotes: dict[str, str] = {}
    for label, quote in QUOTE_LINE.findall(tail):
        cleaned = quote.strip().strip(_QUOTE_MARKS).strip()
        if _says_unused(cleaned):
            continue  # a line for a source that the answer does not use
        quotes.setdefault(label.upper(), cleaned)  # the first quote of a source counts
    return text.strip(), quotes


def _says_unused(quote: str) -> bool:
    """Models write a line for every source, also those they did not use: [S2] "NOT_FOUND"."""
    word = quote.strip(" .:-()").upper().replace(" ", "_")
    return word in {"", NOT_FOUND, "N/A", "NA", "NONE", "NOT_USED", "UNUSED"}


def _check(label: str, quote: str | None, source: Source | None, sources: list[Source]) -> Citation:
    if source is None:
        return Citation(label, quote, None, "unknown_source", None)
    if not quote:
        return Citation(label, None, source, "no_quote", source.page_start)
    if len(normalize_for_match(quote)) < MIN_QUOTE_CHARS:
        return Citation(label, quote, source, "quote_too_short", source.page_start)
    if not quote_in_text(quote, source.text):
        # Models mix up the numbers of neighbouring sources. The quote then still proves
        # something, only about the source it is in, and that is the page to show.
        other = next((s for s in sources if s is not source and quote_in_text(quote, s.text)), None)
        if other is None:
            return Citation(label, quote, source, "quote_not_found", source.page_start)
        return Citation(label, quote, other, None, _page_of(quote, other), found_in=other.label)
    return Citation(label, quote, source, None, _page_of(quote, source))


def _page_of(quote: str, source: Source) -> int:
    for page in range(source.page_start, source.page_end + 1):
        if quote_in_text(quote, source.page_texts.get(page, "")):
            return page
    return source.page_start  # split across two pages, or the page texts were not loaded
