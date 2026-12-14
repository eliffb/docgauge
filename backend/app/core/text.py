import re
import unicodedata

# PostgreSQL text cannot hold NUL, and other control characters only add noise.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f￿]")


def clean_text(raw: str) -> str:
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", text)
    # One form for letters such as "ş", which can also be stored as "s" plus a cedilla.
    return unicodedata.normalize("NFC", text)
