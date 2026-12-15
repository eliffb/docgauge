from collections.abc import Callable
from typing import Any, get_args
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.search import get_embedder, get_reranker
from app.db.models import Document, User, Workspace
from app.db.repositories.indexes import IndexRepository
from app.db.repositories.search import SparseRanking
from app.modules.documents.config import config_hash
from app.modules.providers.inference import DIMENSIONS, InferenceUnavailableError
from app.modules.retrieval.service import RetrievalService
from tests.integration.conftest import auth_header, build_document

pytestmark = pytest.mark.integration


def direction(*values: float) -> list[float]:
    return [*values, *[0.0] * (DIMENSIONS - len(values))]


class QuestionEmbedder:
    vector = direction(1)
    error: Exception | None = None

    def __init__(self) -> None:
        self.kinds: list[str] = []

    def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
        self.kinds.append(kind)
        if self.error:
            raise self.error
        return [self.vector for _ in texts]


class Setup:
    def __init__(self, db: Session, client: TestClient, user: User, workspace: Workspace) -> None:
        self.db, self.client, self.user, self.workspace = db, client, user, workspace

    def add(
        self,
        *chunks: tuple[str, list[float]],
        language: str = "turkish",
        workspace: Workspace | None = None,
        settings: str | None = None,
    ) -> Document:
        """A document with these (text, embedding) chunks, one per page."""
        document = build_document(workspace or self.workspace, checksum=uuid4().hex * 2)
        self.db.add(document)
        self.db.flush()
        indexes = IndexRepository(self.db)
        indexes.replace(
            document_id=document.id,
            pipeline_config_id=indexes.ensure_config(
                config_hash=settings or config_hash(), config={}
            ),
            language=language,
            chunks=[
                {
                    "content": text,
                    "heading_path": [],
                    "page_start": page,
                    "page_end": page,
                    "search_text": text,
                }
                for page, (text, _) in enumerate(chunks, start=1)
            ],
            embeddings=[embedding for _, embedding in chunks],
        )
        return document

    def search(self, query: str, **options: Any) -> Any:
        response = self.client.post(
            f"/api/v1/workspaces/{self.workspace.id}/search",
            headers=auth_header(self.user),
            json={"query": query, **options},
        )
        assert response.status_code == 200, response.text
        return response.json()

    def texts(self, query: str, **options: Any) -> list[str]:
        return [hit["chunk"]["content"] for hit in self.search(query, **options)["hits"]]


@pytest.fixture
def embedder(app: FastAPI) -> QuestionEmbedder:
    embedder = QuestionEmbedder()
    app.dependency_overrides[get_embedder] = lambda: embedder
    return embedder


@pytest.fixture
def setup(
    db: Session,
    client: TestClient,
    embedder: QuestionEmbedder,
    make_user: Callable[[], User],
    make_workspace: Callable[[User], Workspace],
) -> Setup:
    user = make_user()
    return Setup(db, client, user, make_workspace(user))


def test_hybrid_search_explains_where_each_hit_comes_from(setup: Setup) -> None:
    document = setup.add(
        ("Yıllık izin yirmi gündür.", direction(0.8, 0.6)),
        ("Bulut maliyeti 20 avrodur.", direction(0.6, 0.8)),
        ("Garanti iki yıldır.", direction(0, 1)),
    )

    body = setup.search("bulut maliyetleri")

    first, second, third = body["hits"]
    # Second by meaning but the only one with the words, so it wins.
    assert first["chunk"] == {
        "chunk_id": first["chunk"]["chunk_id"],
        "document_id": str(document.id),
        "filename": "report.pdf",
        "content": "Bulut maliyeti 20 avrodur.",
        "heading_path": [],
        "page_start": 2,
        "page_end": 2,
    }
    assert first["dense"] == {"rank": 2, "score": pytest.approx(0.6)}
    assert first["sparse"]["rank"] == 1
    assert first["score"] == pytest.approx(1 / 62 + 1 / 61)
    assert second["dense"] == {"rank": 1, "score": pytest.approx(0.8)}
    assert (second["sparse"], third["sparse"]) == (None, None)
    assert body["documents_not_searched"] == 0


def test_the_question_is_embedded_as_a_query(setup: Setup, embedder: QuestionEmbedder) -> None:
    setup.add(("Garanti iki yıldır.", direction(1)))

    setup.search("garanti")

    # Models such as Qwen3-Embedding put an instruction before queries only.
    assert embedder.kinds == ["query"]


def test_modes_and_limit(setup: Setup, embedder: QuestionEmbedder) -> None:
    setup.add(("elma", direction(0, 1)), ("armut", direction(1)))

    assert setup.texts("elma", mode="dense") == ["armut", "elma"]
    assert setup.texts("elma", mode="dense", limit=1) == ["armut"]
    embedder.error = InferenceUnavailableError()
    assert setup.texts("elma", mode="sparse") == ["elma"]  # does not need the model


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("IŞIK HIZI", "ışık nedir"),
        ("Işık hızı", "IŞIK"),
        ("İSTANBUL ŞUBESİ", "istanbul"),
        ("Şubelerin gelirleri arttı", "sube geliri"),
        ("Isparta", "ısparta"),
        ("Toplam 1.344 bin TL", "1.344"),
        ("Kural I6 geçerlidir", "i6"),
        ("O'nun \\ işareti ve 'tırnak'", "tırnak ' \\ | & !"),
    ],
)
def test_turkish_words_are_found(setup: Setup, text: str, question: str) -> None:
    setup.add((text, direction(0, 1)), ("Başka bir konu", direction(0, 1)))

    assert setup.texts(question, mode="sparse") == [text]


def test_each_document_is_searched_in_its_own_language(setup: Setup) -> None:
    setup.add(("The branches were growing", direction(1)), language="english")
    setup.add(("XR-200 cihazı", direction(1)), language="simple")

    assert setup.texts("branch", mode="sparse") == ["The branches were growing"]
    assert setup.texts("cihazı", mode="sparse") == ["XR-200 cihazı"]


def test_question_of_stop_words_finds_nothing_by_words(setup: Setup) -> None:
    setup.add(("ve bu bir için", direction(1)))

    assert setup.texts("ve bu için", mode="sparse") == []
    assert len(setup.texts("ve bu için")) == 1  # but still by meaning


def test_only_the_own_workspace_is_searched(
    setup: Setup, make_user: Callable[[], User], make_workspace: Callable[[User], Workspace]
) -> None:
    foreign = setup.add(("gizli rapor", direction(1)), workspace=make_workspace(make_user()))

    for mode in ("dense", "sparse", "hybrid"):
        assert setup.texts("gizli", mode=mode) == []
        assert setup.texts("gizli", mode=mode, document_ids=[str(foreign.id)]) == []
    found = setup.search("gizli", document_ids=[str(foreign.id)])
    assert found["documents_not_searched"] == 0  # must not reveal that it exists


def test_choosing_documents(setup: Setup) -> None:
    first = setup.add(("elma", direction(1)))
    setup.add(("elma suyu", direction(1)))

    assert setup.texts("elma", document_ids=[str(first.id)]) == ["elma"]


def test_outdated_documents_are_counted_but_not_searched(setup: Setup) -> None:
    current = setup.add(("elma", direction(1)))
    outdated = setup.add(("elma eski", direction(1)), settings="0" * 64)

    body = setup.search("elma")

    assert [hit["chunk"]["content"] for hit in body["hits"]] == ["elma"]
    assert body["documents_not_searched"] == 1
    one = setup.search("elma", document_ids=[str(current.id)])
    assert one["documents_not_searched"] == 0
    other = setup.search("elma", document_ids=[str(outdated.id)])
    assert (other["hits"], other["documents_not_searched"]) == ([], 1)


def test_search_without_the_model_is_an_error(setup: Setup, embedder: QuestionEmbedder) -> None:
    embedder.error = InferenceUnavailableError()

    response = setup.client.post(
        f"/api/v1/workspaces/{setup.workspace.id}/search",
        headers=auth_header(setup.user),
        json={"query": "elma"},
    )

    assert (response.status_code, response.json()["code"]) == (503, "search_unavailable")


@pytest.mark.parametrize(
    "body",
    [
        {"query": ""},
        {"query": " \u0000 \n"},
        {"query": "x" * 1001},
        {"query": "x", "limit": 31},
        {"query": "x", "document_ids": []},
        {"query": "x", "mode": "magic"},
    ],
)
def test_invalid_requests(setup: Setup, body: dict[str, object]) -> None:
    response = setup.client.post(
        f"/api/v1/workspaces/{setup.workspace.id}/search",
        headers=auth_header(setup.user),
        json=body,
    )
    assert response.status_code == 422


def test_control_characters_in_a_question_are_harmless(setup: Setup) -> None:
    setup.add(("elma", direction(1)))

    assert setup.texts("el\u0000ma", mode="sparse") == ["elma"]


def test_equal_scores_keep_the_reading_order(setup: Setup) -> None:
    setup.add(*((f"elma {number}", direction(1)) for number in range(10)))

    for mode in ("dense", "sparse", "hybrid"):
        assert setup.texts("elma", mode=mode) == [f"elma {number}" for number in range(10)]


class LengthReranker:
    """Prefers long texts, which the searches before do not."""

    error: Exception | None = None

    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    def score(self, query: str, texts: list[str]) -> list[float]:
        if self.error:
            raise self.error
        self.calls.append((query, len(texts)))
        return [len(text) / 1000 for text in texts]


@pytest.fixture
def reranker(app: FastAPI) -> LengthReranker:
    reranker = LengthReranker()
    app.dependency_overrides[get_reranker] = lambda: reranker
    return reranker


def test_reranking_replaces_the_order_of_the_candidates(
    setup: Setup, reranker: LengthReranker
) -> None:
    setup.add(*((f"elma {'x' * number}", direction(1)) for number in range(40)))

    body = setup.search("elma", rerank=True, limit=2, mode="dense")

    # The 30 best candidates, although only two hits were asked for. The longest of them win.
    assert reranker.calls == [("elma", 30)]
    assert [len(hit["chunk"]["content"]) for hit in body["hits"]] == [34, 33]
    assert body["hits"][0]["rerank"] == {"rank": 1, "score": pytest.approx(0.034)}
    assert body["hits"][0]["dense"]["rank"] == 30


def test_reranking_nothing(setup: Setup, reranker: LengthReranker) -> None:
    assert setup.texts("elma", rerank=True) == []
    assert reranker.calls == []


def test_reranking_is_only_done_on_request(setup: Setup, reranker: LengthReranker) -> None:
    setup.add(("elma", direction(1)))

    assert setup.search("elma")["hits"][0]["rerank"] is None
    assert reranker.calls == []


def test_reranking_problems_are_reported(setup: Setup, app: FastAPI) -> None:
    setup.add(("elma", direction(1)))

    def ask() -> tuple[int, str]:
        response = setup.client.post(
            f"/api/v1/workspaces/{setup.workspace.id}/search",
            headers=auth_header(setup.user),
            json={"query": "elma", "rerank": True},
        )
        return response.status_code, response.json()["code"]

    assert ask() == (400, "reranking_disabled")  # the default settings have no reranker
    broken = LengthReranker()
    broken.error = InferenceUnavailableError()
    app.dependency_overrides[get_reranker] = lambda: broken
    assert ask() == (503, "search_unavailable")


def sparse_texts(setup: Setup, query: str, ranking: SparseRanking) -> list[str]:
    service = RetrievalService(
        session=setup.db, embedder=QuestionEmbedder(), config_hash=config_hash()
    )
    result = service.search(
        workspace_id=setup.workspace.id, query=query, mode="sparse", sparse_ranking=ranking
    )
    return [hit.chunk.content for hit in result.hits]


def test_bm25_values_rare_words_more(
    setup: Setup, make_user: Callable[[], User], make_workspace: Callable[[User], Workspace]
) -> None:
    common = [(f"Rapor {n}: rapor rapor rapor.", direction(1)) for n in range(5)]
    setup.add(*common, ("Fesih bildirimi yazılı yapılır.", direction(1)))
    # Another workspace: neither found nor counted for the rarity of words.
    setup.add(("Fesih fesih fesih.", direction(1)), workspace=make_workspace(make_user()))

    found = sparse_texts(setup, "rapor fesih", "bm25")

    assert found[0] == "Fesih bildirimi yazılı yapılır."
    assert len(found) == 6
    for ranking in get_args(SparseRanking):
        assert sorted(sparse_texts(setup, "rapor fesih", ranking)) == sorted(found)


def test_bm25_finds_nothing_for_unknown_words(setup: Setup) -> None:
    setup.add(("Garanti iki yıldır.", direction(1)))

    assert sparse_texts(setup, "kuantum", "bm25") == []
    assert sparse_texts(setup, "ve ile", "bm25") == []  # stop words only
