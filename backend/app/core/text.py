import re
import unicodedata
from collections.abc import Sequence

# PostgreSQL text cannot hold NUL, and other control characters only add noise.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f￿]")


def clean_text(raw: str) -> str:
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", text)
    # One form for letters such as "ş", which can also be stored as "s" plus a cedilla.
    return unicodedata.normalize("NFC", text)


def with_headings(heading_path: Sequence[str], content: str) -> str:
    """What the models read. Headings say what a sentence such as "It rose by 12%" is about."""
    return "\n\n".join(filter(None, [" > ".join(heading_path), content]))


_HYPHENATED = re.compile(r"(\w)[-\u00ad]\s*\n\s*(\w)")  # \u00ad: soft hyphen
_SPACE = re.compile(r"\s+")
_ELLIPSIS = re.compile(r"\.\.\.|\u2026")
_IN_WORD_HYPHEN = re.compile(r"(\w)-(\w)")
# Quote marks become one, since OCR confuses them, and dashes become a hyphen. Written as
# escapes because they look like plain ones.
_SAME = str.maketrans(
    {"\u2018": "'", "\u2019": "'", "\u201c": "'", "\u201d": "'", '"': "'"}
    | {"\u2013": "-", "\u2014": "-"}
)


def normalize_for_match(text: str, *, join_hyphenated: bool = False) -> str:
    """Differences that a reader does not see: line breaks, case, quote marks.

    A hyphen at the end of a line is kept, or with join_hyphenated, removed with the break.
    """
    text = unicodedata.normalize("NFC", text)
    text = _HYPHENATED.sub(r"\1\2" if join_hyphenated else r"\1-\2", text)
    # Turkish first: "I".lower() would give "i" instead of "ı". English text changes the same
    # way on both sides, so it still matches.
    text = text.replace("İ", "i").replace("I", "ı").lower().translate(_SAME)
    return _SPACE.sub(" ", text).strip()


def quote_in_text(quote: str, text: str) -> bool:
    """Whether a quote is in a text, as a reader would judge it.

    A hyphen at the end of a line may split a word ("gerek-\nli") or belong to it, so both are
    tried. A PDF may also keep the hyphen of a word that it no longer breaks ("illus-trated"):
    last, hyphens inside words are left out on both sides. "..." or "…" in a quote stand
    for left-out words: the parts must come in order.
    """
    parts = [normalize_for_match(part) for part in _ELLIPSIS.split(quote)]
    parts = [part for part in parts if part]
    if not parts:
        return False
    variants = [
        (parts, normalize_for_match(text)),
        (parts, normalize_for_match(text, join_hyphenated=True)),
        (
            [_IN_WORD_HYPHEN.sub(r"\1\2", part) for part in parts],
            _IN_WORD_HYPHEN.sub(r"\1\2", normalize_for_match(text, join_hyphenated=True)),
        ),
    ]
    return any(_in_order(wanted, haystack) for wanted, haystack in variants)


def _in_order(parts: list[str], haystack: str) -> bool:
    position = 0
    for part in parts:
        found = haystack.find(part, position)
        if found < 0:
            return False
        position = found + len(part)
    return True
