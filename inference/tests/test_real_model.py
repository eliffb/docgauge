"""Needs a running service with the real models, named by INFERENCE_URL. Skipped otherwise."""

import os

import httpx2
import pytest

URL = os.environ.get("INFERENCE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="INFERENCE_URL is not set")

PASSAGES = [
    "İstanbul şubesinin 2026 cirosu 1.344 bin TL oldu.",
    "Çalışanlar yılda yirmi gün ücretli izin kullanabilir.",
    "The warranty covers manufacturing defects for two years.",
]


def embed(texts: list[str], kind: str = "document") -> list[list[float]]:
    response = httpx2.post(f"{URL}/embed", json={"texts": texts, "kind": kind}, timeout=120)
    assert response.status_code == 200, response.text
    embeddings: list[list[float]] = response.json()["embeddings"]
    return embeddings


def scores(query: list[float], passages: list[list[float]]) -> list[float]:
    return [sum(a * b for a, b in zip(query, passage, strict=True)) for passage in passages]


QUESTIONS = pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("İstanbul'da ne kadar gelir elde edildi?", 0),
        ("Tatil hakkım kaç gün?", 1),
        ("How many vacation days do employees get?", 1),  # English question, Turkish answer
        ("Ürün bozulursa kaç yıl garanti var?", 2),  # and the other way round
    ],
)


@QUESTIONS
def test_finds_the_answer_by_meaning(question: str, expected: int) -> None:
    (query,) = embed([question], "query")
    passages = embed(PASSAGES)

    found = scores(query, passages)

    assert len(query) == 1024
    assert found.index(max(found)) == expected, found


def test_the_result_does_not_depend_on_the_other_texts_of_a_request() -> None:
    (alone,) = embed(PASSAGES[:1])
    with_others = embed([PASSAGES[0], "uzun metin " * 200])[0]

    assert scores(alone, [with_others])[0] > 0.9999


@QUESTIONS
def test_reranker_prefers_the_answer(question: str, expected: int) -> None:
    response = httpx2.post(
        f"{URL}/rerank", json={"query": question, "texts": PASSAGES}, timeout=120
    )
    if response.status_code == 404:
        pytest.skip("the service runs without a reranker")

    found = response.json()["scores"]

    assert found.index(max(found)) == expected, found
    assert all(0 <= score <= 1 for score in found)
