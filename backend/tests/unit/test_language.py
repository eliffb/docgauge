"""The answer's language: the rule that a question is answered in its own language."""

import pytest

from app.modules.evaluation.judge import Judgement, language_rule
from app.modules.evaluation.language import answer_language
from tests.unit.test_correctness import kurul


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Kurul, dokuz üyeden oluşur. [S3]", "tr"),
        ("Tüketici, on dört gün içinde cayma hakkına sahiptir.", "tr"),
        ("The GOVERN function has six categories. [S1]", "en"),
        # A Turkish name in an English sentence does not make it Turkish.
        ("The Kişisel Verileri Koruma Kurulu is composed of nine members.", "en"),
        # A quotation from the documents is not the answer's own text.
        ('There are nine members. [S1] "Kurul, başkan dâhil dokuz üyeden oluşur."', "en"),
        # Too few words of its own: a number, a name, an identifier.
        ("Six [S1].", None),
        ("GV.SC [S1]", None),
        ("8 40 [S1]", None),
        ('Ankara [S3] "Kurumun merkezi Ankara”dadır.', None),
    ],
)
def test_the_language_of_an_answer(text: str, language: str | None) -> None:
    assert answer_language(text) == language


def test_a_right_answer_in_another_language_is_partial() -> None:
    right = Judgement("correct", "same number", asked=True)
    wrong = Judgement("incorrect", "other number", asked=True)
    english = "The Board is composed of nine members. [S1]"

    capped = language_rule(right, kurul(), english)

    assert (capped.verdict, capped.capped) == ("partial", True)
    assert capped.reason.startswith("answer in English, question in Turkish")
    assert language_rule(right, kurul(), "Kurul dokuz üyeden oluşur.") is right
    assert language_rule(right, kurul(), "Nine.") is right  # no language of its own
    assert language_rule(wrong, kurul(), english) is wrong  # never raised, only capped
