"""Whether an answer is right in substance: are the key parts of the expected answer in it?

Each answerable question lists its key parts (answer_keys): the numbers, names and terms that a
right answer cannot leave out. A key may have alternatives separated by "|". The comparison has
to survive the ways the same thing is written:

- Case in Turkish: "I" is the capital of "ı" and "İ" the capital of "i". Python's lower() gives
  "i" for "I" and "i" plus a combining dot for "İ".
- Letters: "zekâ" and "zeka", "Müdürü" and "mudur" are the same word here.
- Numbers: "30", "otuz" and "thirty"; "15.000" in Turkish and "15,000" in English; "2,5" and
  "2.5"; "15 bin"; "on dört" and "fourteen".
- Endings: Turkish adds suffixes ("onarım", "onarımı", "onarımın"), English plurals. A key word
  matches a word that starts with it, so a key is written as a stem: "onar", "değiş", "owner".

Keys say what must be there, not what must not: an answer with the right number and a wrong
one beside it still matches. That is what a judge (M4) adds.
"""

import re
import unicodedata
from collections.abc import Sequence
from decimal import Decimal
from typing import Literal

Language = Literal["tr", "en"]

_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+|%")

_TURKISH = {
    "sıfır": 0, "bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5, "altı": 6, "yedi": 7,
    "sekiz": 8, "dokuz": 9, "on": 10, "yirmi": 20, "otuz": 30, "kırk": 40, "elli": 50,
    "altmış": 60, "yetmiş": 70, "seksen": 80, "doksan": 90,
}  # fmt: skip
_TURKISH_SCALES = {"yüz": 100, "bin": 1000, "milyon": 10**6, "milyar": 10**9}
# Endings after a number word: "biri", "ikisi", "otuzu", "dokuzda", "birini".
_TURKISH_ENDINGS = (
    "i ı u ü si sı su sü e a ye ya de da te ta den dan ten tan in ın un ün nin nın nun nün "
    "ini ını unu ünü ine ına unu üne inde ında unda ünde"
).split()
# Words that look like a number with an ending but are not one: "yüzde" is "per cent",
# "ona" and "onu" are "to him" and "him".
_NOT_NUMBERS = {"yüzde", "ona", "onu", "onun", "onda", "ondan"}

_ENGLISH = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}  # fmt: skip
_ENGLISH_SCALES = {"hundred": 100, "thousand": 1000, "million": 10**6, "billion": 10**9}

_THOUSANDS = {"tr": ".", "en": ","}


def lower(text: str, language: Language) -> str:
    text = unicodedata.normalize("NFC", text)
    if language == "tr":
        text = text.replace("I", "ı").replace("İ", "i")
    return text.lower()


def fold(word: str) -> str:
    """Without accents and with "ı" as "i": what is left differs in meaning, not in spelling."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c))
    return plain.replace("ı", "i")


def parse_digits(token: str, language: Language) -> Decimal:
    """'15.000' is fifteen thousand in Turkish and fifteen in English; '2,5' the other way."""
    if "." in token and "," in token:
        decimal = "." if token.rfind(".") > token.rfind(",") else ","
    else:
        separator = "." if "." in token else "," if "," in token else ""
        parts = token.split(separator) if separator else [token]
        if len(parts) > 2:  # 1.000.000
            decimal = "," if separator == "." else "."
        elif len(parts) == 2 and separator == _THOUSANDS[language] and len(parts[1]) == 3:
            decimal = "," if separator == "." else "."
        else:
            decimal = separator
    if not decimal:
        return Decimal(token)
    thousands = "," if decimal == "." else "."
    return Decimal(token.replace(thousands, "").replace(decimal, "."))


def _number_word(word: str, language: Language) -> tuple[int, bool] | None:
    """(value, is a scale like "hundred") for a number word, else None."""
    words, scales = (_TURKISH, _TURKISH_SCALES) if language == "tr" else (_ENGLISH, _ENGLISH_SCALES)
    if word in words:
        return words[word], False
    if word in scales:
        return scales[word], True
    if language == "tr" and word not in _NOT_NUMBERS:
        for ending in _TURKISH_ENDINGS:
            stem = word.removesuffix(ending)
            if stem != word and (stem in words or stem in scales):
                return (words[stem], False) if stem in words else (scales[stem], True)
    return None


def _number(value: Decimal) -> str:
    return "#" + format(value.normalize(), "f")


def tokens(text: str, language: Language) -> list[str]:
    """Words folded, numbers as "#" and their value: "On dört gün" -> ["#14", "gun"]."""
    raw = _TOKEN.findall(lower(text, language))
    out: list[str] = []
    total = Decimal(0)
    current = Decimal(0)
    active = False  # inside a number
    after_digits = False  # the number so far was written in digits

    def flush() -> None:
        nonlocal total, current, active, after_digits
        if active:
            out.append(_number(total + current))
        total, current, active, after_digits = Decimal(0), Decimal(0), False, False

    for index, piece in enumerate(raw):
        if piece[0].isdigit():
            flush()
            current, active, after_digits = parse_digits(piece, language), True, True
            continue
        word = _number_word(piece, language)
        if word is not None:
            value, scale = word
            if scale:
                if value == 100:
                    current = (current or Decimal(1)) * value
                else:
                    total += (current or Decimal(1)) * value
                    current = Decimal(0)
            else:
                # "on dört" is 14, "iki üç" two numbers, "yirmi otuz" two numbers.
                if active and (after_digits or (current % 100 and (value >= 10 or current % 10))):
                    flush()
                current += value
            active = True
            continue
        if piece == "and" and active and index + 1 < len(raw):
            if _number_word(raw[index + 1], language) is not None:
                continue  # "one hundred and five"
        flush()
        out.append(piece if piece == "%" else fold(piece))
    flush()
    return out


def _same(key: str, word: str) -> bool:
    if key.startswith("#") or word.startswith("#"):
        return key == word
    return word.startswith(key)


def _contains(answer: Sequence[str], key: Sequence[str]) -> bool:
    return any(
        all(_same(k, answer[start + offset]) for offset, k in enumerate(key))
        for start in range(len(answer) - len(key) + 1)
    )


def missing_keys(keys: Sequence[str], answer: str, language: Language) -> list[str]:
    """The keys none of whose alternatives is in the answer."""
    words = tokens(answer, language)
    return [
        key
        for key in keys
        if not any(
            _contains(words, tokens(alternative, language))
            for alternative in key.split("|")
            if alternative.strip()
        )
    ]
