from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.db.models import User, Workspace
from app.db.repositories.indexes import IndexRepository
from app.modules.documents.config import config_hash
from app.modules.evaluation.dataset import Dataset
from app.modules.evaluation.retrieval import VARIANTS, markdown, run
from app.modules.providers.inference import DIMENSIONS
from app.modules.retrieval.service import RetrievalService
from tests.integration.conftest import build_document

MEANING = [1.0] + [0.0] * (DIMENSIONS - 1)
OTHER = [0.0, 1.0] + [0.0] * (DIMENSIONS - 2)


class Embedder:
    def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
        return [MEANING for _ in texts]


def add_document(db: Session, workspace: Workspace, pages: list[tuple[str, list[float]]]) -> UUID:
    document = build_document(workspace, checksum=uuid4().hex * 2)
    db.add(document)
    db.flush()
    indexes = IndexRepository(db)
    indexes.replace(
        document_id=document.id,
        pipeline_config_id=indexes.ensure_config(config_hash=config_hash(), config={}),
        language="turkish",
        chunks=[
            {
                "content": text,
                "heading_path": [],
                "page_start": page,
                "page_end": page,
                "search_text": text,
            }
            for page, (text, _) in enumerate(pages, start=1)
        ],
        embeddings=[vector for _, vector in pages],
    )
    return document.id


def question(id_: str, text: str, page: int | None, **changes: Any) -> dict[str, Any]:
    evidence = [{"document": "law", "page": page, "quote": "long enough quote"}] if page else []
    return {
        "id": id_,
        "split": "dev",
        "language": "tr",
        "type": "fact" if page else "unanswerable",
        "question": text,
        "answer": "x" if page else None,
        "answer_format": "text" if page else "none",
        "evidence": evidence,
        "status": "draft",
        **changes,
    }


def test_every_setting_is_measured_on_the_documents_of_the_dataset(
    db: Session, make_user: Callable[[], User], make_workspace: Callable[[User], Workspace]
) -> None:
    workspace = make_workspace(make_user())
    law = add_document(
        db,
        workspace,
        [
            ("Kanunun amacı kişisel verileri korumaktır.", OTHER),
            ("Kurul dokuz üyeden oluşur.", MEANING),
            ("Şikâyet altmış gün içinde yapılır.", OTHER),
        ],
    )
    # Same workspace, not in the dataset: never a result. It would beat everything otherwise.
    add_document(db, workspace, [("Kurul dokuz üyeden oluşur.", MEANING)])
    dataset = Dataset.model_validate(
        {
            "name": "tiny",
            "version": 1,
            "description": "For tests.",
            "documents": [
                {
                    "id": "law",
                    "title": "Law",
                    "language": "tr",
                    "url": "https://example.test/law.pdf",
                    "sha256": "0" * 64,
                    "pages": 3,
                    "license": "Public domain",
                }
            ],
            "questions": [
                question("q-01", "Kurul kaç üyeden oluşur?", 2),
                question("q-02", "Şikâyet süresi nedir?", 3, language="en"),
                question("q-03", "Hava nasıl?", None),
            ],
        }
    )
    service = RetrievalService(session=db, embedder=Embedder(), config_hash=config_hash())

    report = run(
        service,
        workspace_id=workspace.id,
        dataset=dataset,
        documents={"law": law},
        variants=[variant for variant in VARIANTS if not variant.rerank],
    )

    results = {entry.variant.name: entry for entry in report}
    assert len(results) == 7
    # Unanswerable questions are not part of a retrieval score.
    assert [r.question.id for r in results["dense"].results] == ["q-01", "q-02"]
    # Dense: the vector of page 2 fits every question. Pages 1 and 3 tie and keep reading order.
    assert [r.first_hit for r in results["dense"].results] == [1, 3]
    for name in ["sparse (ts_rank_cd)", "sparse (ts_rank)", "sparse (BM25)", "hybrid (ts_rank)"]:
        assert [r.recall_at_1 for r in results[name].results] == [1, 1], name

    table = markdown(dataset, report)
    assert "2 questions with an answer" in table
    assert "| dense | 50.0 | 100.0 | 0.667 |" in table
    assert "Recall@5 by question language:" in table
    assert "| Search | en (1) | tr (1) |" in table
