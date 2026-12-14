"""PostgreSQL full-text search that also works for Turkish.

Documents and questions must go through the same steps, so both use this module.
"""

from typing import Any

from sqlalchemy import ColumnElement, Select, Text, cast, func, literal, select
from sqlalchemy.dialects.postgresql import REGCONFIG, TSQUERY, TSVECTOR

# Raise it whenever the stored vectors would change.
VERSION = "1"


def to_search_vector(language: str, text: ColumnElement[str]) -> ColumnElement[Any]:
    """The word stems of the text. `language` is turkish, english or simple."""
    if language == "turkish":
        # PostgreSQL makes "i" out of "I", so "IŞIK" would never match "ışık".
        text = func.translate(text, "Iİ", "ıi")
    stems = func.to_tsvector(cast(literal(language), REGCONFIG), text)
    # Only now, because the stemmer needs the real letters. People often type "sube" for "şube".
    return cast(func.translate(cast(stems, Text), "ışğüöçâîû", "isguocaiu"), TSVECTOR)


def to_any_word_query(language: str, text: str) -> Select[Any]:
    """Matches texts with at least one word of the question. NULL if it has only stop words.

    The query functions of PostgreSQL demand every word, which almost no text fulfils for a
    question in natural language.
    """
    stems = func.unnest(func.tsvector_to_array(to_search_vector(language, literal(text))))
    stem = stems.column_valued("stem")
    return select(cast(func.string_agg(func.quote_literal(stem), " | "), TSQUERY))
