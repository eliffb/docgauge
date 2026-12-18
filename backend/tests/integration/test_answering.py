from collections.abc import Callable
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.db.models import DocumentPage, User, Workspace
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.indexes import IndexRepository
from app.modules.answering.service import AnswerService
from app.modules.documents.config import config_hash
from app.modules.providers.llm.base import GenerationRequest
from app.modules.providers.llm.config import ModelConfig
from app.modules.providers.llm.fake import FakeLLMProvider
from app.modules.retrieval.service import RetrievalService
from tests.integration.conftest import build_document
from tests.integration.test_evaluation import MEANING, OTHER, Embedder, add_document

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

MODEL = ModelConfig(id="fake", label="Fake", provider="fake", model="fake")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def workspace(
    make_user: Callable[[], User], make_workspace: Callable[[User], Workspace]
) -> Workspace:
    return make_workspace(make_user())


def service(db: Session, provider: FakeLLMProvider) -> AnswerService:
    retrieval = RetrievalService(session=db, embedder=Embedder(), config_hash=config_hash())
    return AnswerService(
        retrieval=retrieval, documents=DocumentRepository(db), provider=provider, model=MODEL
    )


def user_text(request: GenerationRequest) -> str:
    return "".join(part.text for part in request.messages[-1].parts)  # type: ignore[union-attr]


async def test_an_answer_with_a_verified_source(db: Session, workspace: Workspace) -> None:
    document_id = add_document(
        db,
        workspace,
        [
            ("Kanunun amacı kişisel verileri korumaktır.", OTHER),
            ("Kurul dokuz üyeden oluşur.", MEANING),
        ],
    )

    def answer(request: GenerationRequest) -> str:
        assert '<source id="S1" document="report.pdf" pages="2">' in user_text(request)
        return 'Kurul dokuz üyedir [S1].\n---\n[S1] "dokuz üyeden oluşur"'

    fake = FakeLLMProvider(answer)
    answers = service(db, fake)
    question = "Kurul kaç üyeden oluşur?"
    sources = answers.find_sources(workspace_id=workspace.id, question=question)
    result = await answers.generate(question, sources)

    assert result.found
    assert result.text == "Kurul dokuz üyedir [S1]."
    (citation,) = result.citations
    assert citation.verified
    assert (citation.source and citation.source.document_id, citation.page) == (document_id, 2)
    assert [source.label for source in result.sources] == ["S1", "S2"]
    assert result.prompt_version == "answer-v2"
    assert result.generation is not None and result.generation.served_model == "fake"
    (request,) = fake.requests
    assert [message.role for message in request.messages] == ["system", "user"]
    assert user_text(request).endswith("Question: Kurul kaç üyeden oluşur?")


async def test_without_sources_the_model_is_not_asked(db: Session, workspace: Workspace) -> None:
    fake = FakeLLMProvider()
    answers = service(db, fake)
    sources = answers.find_sources(workspace_id=workspace.id, question="Kurul kaç üyeli?")
    result = await answers.generate("Kurul kaç üyeli?", sources)

    assert (result.found, result.citations, result.generation) == (False, [], None)
    assert fake.requests == []


async def test_a_quote_is_placed_on_its_page(db: Session, workspace: Workspace) -> None:
    document = build_document(workspace, checksum=uuid4().hex * 2)
    db.add(document)
    db.flush()
    pages = ["Tüketici on dört gün içinde cayma hakkına sahiptir.", "Süre teslim günü başlar."]
    for number, text in enumerate(pages, start=1):
        db.add(
            DocumentPage(
                document_id=document.id,
                page_number=number,
                extracted_text=text,
                extraction_method="native",
            )
        )
    indexes = IndexRepository(db)
    indexes.replace(
        document_id=document.id,
        pipeline_config_id=indexes.ensure_config(config_hash=config_hash(), config={}),
        language="turkish",
        chunks=[
            {
                "content": " ".join(pages),
                "heading_path": [],
                "page_start": 1,
                "page_end": 2,
                "search_text": " ".join(pages),
            }
        ],
        embeddings=[MEANING],
    )
    fake = FakeLLMProvider(lambda _: 'Teslimle başlar [S1].\n---\n[S1] "Süre teslim günü başlar"')
    answers = service(db, fake)
    sources = answers.find_sources(workspace_id=workspace.id, question="Süre ne zaman başlar?")
    result = await answers.generate("Süre ne zaman başlar?", sources)

    assert sources[0].page_texts == {1: pages[0], 2: pages[1]}
    assert result.citations[0].verified
    assert result.citations[0].page == 2
