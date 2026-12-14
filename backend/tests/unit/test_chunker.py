from itertools import pairwise

from app.modules.documents.chunker import MAX_CHARS, MIN_CHARS, OVERLAP_CHARS, Chunk, chunk_pages
from app.modules.documents.parsers.base import ParsedPage


def chunk(*pages: str, markdown: bool = True) -> list[Chunk]:
    layout = {"format": "markdown"} if markdown else {}
    chunks = chunk_pages(ParsedPage(n, text, layout=layout) for n, text in enumerate(pages, 1))
    assert all(0 < len(item.content) <= MAX_CHARS for item in chunks)
    return chunks


def sentences(count: int, word: str = "Gelir") -> list[str]:
    return [f"{word} {n} numaralı şubede geçen yıla göre arttı." for n in range(count)]


def test_short_document_is_one_chunk_over_several_pages() -> None:
    assert chunk("Birinci sayfa.", "", "Üçüncü sayfa.", markdown=False) == [
        Chunk("Birinci sayfa.\n\nÜçüncü sayfa.", (), page_start=1, page_end=3)
    ]


def test_pages_without_text_give_no_chunks() -> None:
    assert chunk("", " \n\n ") == []


def test_long_text_is_cut_after_sentences_and_overlaps() -> None:
    source = sentences(100)

    chunks = chunk(" ".join(source))

    assert len(chunks) > 2
    for before, after in pairwise(chunks):
        assert before.content.endswith("arttı.")
        repeated = after.content.split(". ")[0]
        assert repeated in before.content[-OVERLAP_CHARS:]
    found = " ".join(item.content for item in chunks)
    assert all(sentence in found for sentence in source)


def test_pages_of_each_chunk() -> None:
    chunks = chunk(" ".join(sentences(40, "İlk")), " ".join(sentences(40, "Son")))

    assert (chunks[0].page_start, chunks[0].page_end) == (1, 1)
    assert (chunks[-1].page_start, chunks[-1].page_end) == (2, 2)
    for item in chunks:
        assert (item.page_start == 1) == ("İlk" in item.content)
        assert (item.page_end == 2) == ("Son" in item.content)


def test_heading_starts_a_chunk_and_is_remembered() -> None:
    body = " ".join(sentences(12))
    assert len(body) >= MIN_CHARS

    chunks = chunk(f"# Rapor\n\n## Gelir\n\n{body}\n\n## Gider\n\n{body} {body} {body}")

    starts = [(item.content.split("\n")[0], item.heading_path) for item in chunks[:2]]
    assert starts == [("# Rapor", ()), ("## Gider", ("Rapor",))]
    assert chunks[2].heading_path == ("Rapor", "Gider")
    assert "Gider" not in chunks[0].content


def test_short_sections_share_a_chunk() -> None:
    assert len(chunk("## A\n\nBir.\n\n## B\n\nİki.\n\n## C\n\nÜç.")) == 1


def test_heading_is_never_left_alone_at_the_end() -> None:
    for length in range(1, 40):
        text = " ".join(sentences(length))
        for item in chunk(f"{text[: MIN_CHARS - 20]}\n\n## Sonuç\n\n{'x' * 1000}. {text}"):
            assert not item.content.endswith("## Sonuç")


def test_hash_sign_in_plain_text_is_not_a_heading() -> None:
    (only, *rest) = chunk("# 1 numara\n" + " ".join(sentences(60)), markdown=False)

    assert rest
    assert all(item.heading_path == () for item in (only, *rest))


def test_table_is_kept_whole_and_without_padding() -> None:
    text = " ".join(sentences(25))
    table = "| Şube     |  2026 |\n|----------|------:|\n| İstanbul | 1.344 |\n| Ankara   |   816 |"

    chunks = chunk(f"{text}\n\n{table}\n\n{text}")

    compact = "| Şube | 2026 |\n|---|---:|\n| İstanbul | 1.344 |\n| Ankara | 816 |"
    assert sum(compact in item.content for item in chunks) == 1
    assert sum("Ankara" in item.content for item in chunks) == 1


def test_large_table_repeats_its_header() -> None:
    rows = [f"| Şube {n} | {n * 1000} |" for n in range(200)]

    chunks = chunk("\n".join(["| Şube | Gelir |", "|---|---|", *rows]))

    assert len(chunks) > 1
    assert all(item.content.startswith("| Şube | Gelir |\n|---|---|\n") for item in chunks)
    found = [row for item in chunks for row in item.content.split("\n")[2:]]
    assert found == rows


def test_list_is_cut_between_items() -> None:
    items = [f"- madde {n} açıklaması" for n in range(200)]

    chunks = chunk("\n".join(items))

    assert len(chunks) > 1
    assert all(line in items for item in chunks for line in item.content.split("\n"))


def test_text_without_any_structure_still_respects_the_limit() -> None:
    words = [f"kelime{n}" for n in range(1000)]

    assert " ".join(item.content for item in chunk(" ".join(words))).split() == words
    assert "".join(item.content for item in chunk("x" * 5000)) == "x" * 5000
    assert len(chunk("| a |\n|---|\n| " + "y" * 5000 + " |")) > 3
    assert len(chunk("# " + "z" * 5000)) > 3
