import re
from collections.abc import Iterable
from typing import Literal

Language = Literal["turkish", "english", "simple"]

# Frequent words that are not words, or very rare ones, in the other language.
_TURKISH = frozenset(
    "ve bir bu ile için da daha gibi çok ne en ya değil olarak olan ise veya sonra kadar".split()
)
_ENGLISH = frozenset(
    "the of and to is for that with as are by this be from or it was which have".split()
)
_WORD = re.compile(r"[^\W\d_]+")


def detect_language(texts: Iterable[str]) -> Language:
    """Decides how words are reduced to stems. "simple" means unknown: no stems at all."""
    turkish = english = 0
    for text in texts:
        for word in _WORD.findall(text.lower()):
            turkish += word in _TURKISH
            english += word in _ENGLISH
    if turkish == english:
        return "simple"
    return "turkish" if turkish > english else "english"
