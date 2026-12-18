"""The language of an answer, for the rule that a question is answered in its own language.

A judge model was told this rule (judge-v2) and did not apply it, so code applies it: the
model grades the content, this module the language (ADR 20). Only two languages are needed,
Turkish and English, and short function words tell them apart: "the, is, of" against
"ve, bir, için". Letters only Turkish has (ı, ğ, ş, ...) count for less, since Turkish names
such as "Kişisel Verileri Koruma Kurulu" appear in English answers too.

What is not the answer's own text is removed first: source markers ([S1], [Source]) and
quotations from the documents. An answer of fewer than three words left (a number, a name,
an identifier such as GV.SC) has no language.

documents/language.py decides how a whole document is stemmed and counts function words
alone. A short answer often has none ("Kurul, dokuz üyeden oluşur."), so this one also counts
Turkish letters, removes quotations and refuses to guess from fewer than three words.
"""

import re

from app.modules.evaluation.dataset import Language

MIN_WORDS = 3
# "on" is left out: it is English and also Turkish ("on dört").
_ENGLISH = frozenset(
    "the a an is are was were be been of and or to in for with by from that this these it its "
    "as at which who has have had not can must should will there their they between per".split()
)
_TURKISH = frozenset(
    "ve bir bu şu için ile de da en olarak olan veya ya gibi kadar daha çok içinde göre ise "
    "değil var yok her ancak ama ki mi sonra önce arasında tarafından üzere dahil dâhil az".split()
)
_TURKISH_LETTERS = re.compile(r"[çğıöşüâîû]")
_BRACKETS = re.compile(r"\[[^\]]*\]")
_QUOTE = re.compile(r"[\"“„«][^\"”»]*[\"”»]")
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?")
# A Turkish letter in a word counts for a fraction of a function word.
_LETTER_WEIGHT = 0.3


def own_words(text: str) -> list[str]:
    """The answer's own words: without source markers and quotations."""
    text = _QUOTE.sub(" ", _BRACKETS.sub(" ", text))
    return [word.casefold() for word in _WORD.findall(text)]


def answer_language(text: str) -> Language | None:
    """Turkish, English, or None when the answer has too few words of its own or is a mix."""
    words = own_words(text)
    if len(words) < MIN_WORDS:
        return None
    english = sum(word in _ENGLISH for word in words)
    turkish: float = sum(word in _TURKISH for word in words)
    turkish += _LETTER_WEIGHT * sum(bool(_TURKISH_LETTERS.search(word)) for word in words)
    if english > turkish:
        return "en"
    if turkish > english:
        return "tr"
    return None
