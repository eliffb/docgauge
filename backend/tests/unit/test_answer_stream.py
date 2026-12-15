import random

import pytest

from app.modules.answering.citations import parse_answer
from app.modules.answering.stream import VisibleText

OUTPUTS = [
    'Kurul dokuz üyedir [S1].\n---\n[S1] "dokuz üyeden oluşur"',
    'Kurul dokuz üyedir [S1].\n\nBaşkanı kurul seçer [S2].\n---\n[S1] "dokuz"\n[S2] "seçer"',
    '  \nKurul dokuz üyedir [S1].\n[S1] "dokuz üyeden oluşur"\n[S2] "NOT_FOUND"\n',
    "NOT_FOUND",
    "\n\nnot_found, the sources do not say.",
    "Not found in the sources? No: it is nine [S1].",
    "No, it is nine [S1].\n---",
    '[S1] "Kurul dokuz üyeden oluşur."',
    '[S1] Kurul dokuz üyedir.\n---\n[S1] "dokuz"',
    '- birinci madde [S1]\n- ikinci madde [S2]\n\n---\n- [S1] "birinci"',
    '**Önemli:** süre on dört gündür [S1].\n***\n[S1]: "on dört gün"',
    '[S1] ile [S2] aynı şeyi söyler.\nİkisi de dokuz der.\n[S1] "dokuz"',
    "Süre 14 gündür [S1].\n\n[S1] \u2013 \u201con dört gün\u201d\n\nEk bilgi yok.",
    "Kısa cevap",
    "",
]


def shown(output: str, pieces: list[str]) -> str:
    visible = VisibleText()
    return "".join(visible.feed(piece) for piece in pieces) + visible.finish()


def expected(output: str) -> str:
    parsed = parse_answer(output, [])
    return parsed.text if parsed.found else ""


@pytest.mark.parametrize("output", OUTPUTS)
def test_what_is_shown_is_the_answer_without_the_quotes(output: str) -> None:
    assert shown(output, [output]).strip() == expected(output)
    assert shown(output, list(output)).strip() == expected(output)  # one character at a time
    rng = random.Random(output)  # noqa: S311 - only to pick where to cut, the same every run
    for _ in range(50):
        cuts = sorted(rng.sample(range(len(output) + 1), min(4, len(output) + 1)))
        pieces = [output[a:b] for a, b in zip([0, *cuts], [*cuts, len(output)], strict=True)]
        assert shown(output, pieces).strip() == expected(output)


def test_the_answer_is_shown_while_it_is_written() -> None:
    visible = VisibleText()

    assert visible.feed("Kur") == "Kur"
    assert visible.feed("ul dokuz") == "ul dokuz"
    assert visible.feed(" üyedir [S1].\n") == " üyedir [S1].\n"
    assert visible.feed("--") == ""
    assert visible.feed('-\n[S1] "dokuz"') == ""
    assert visible.finish() == ""


def test_not_found_is_never_shown() -> None:
    visible = VisibleText()

    assert visible.feed("NOT") == ""
    assert visible.feed("_FOUND") == ""
    assert visible.feed("\nThe sources do not say.") == ""
    assert visible.finish() == ""


def test_a_line_that_starts_like_a_quote_waits_until_it_is_clear() -> None:
    visible = VisibleText()

    assert visible.feed("Süre on dört gündür.\n") == "Süre on dört gündür.\n"
    assert visible.feed('[S1] "on dört') == ""
    assert visible.feed(' gün"\nAyrıca') == '[S1] "on dört gün"\nAyrıca'
