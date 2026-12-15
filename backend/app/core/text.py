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
