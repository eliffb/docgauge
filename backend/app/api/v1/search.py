from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.api.deps import CurrentMembership, DbSession
from app.config import get_settings
from app.core.text import clean_text
from app.modules.documents.config import config_hash
from app.modules.providers.inference import (
    Embedder,
    InferenceClient,
    InferenceEmbedder,
    InferenceReranker,
    Reranker,
)
from app.modules.retrieval.service import CANDIDATES, RetrievalService, SearchMode

router = APIRouter(tags=["search"])


class SearchRequest(BaseModel):
    query: Annotated[
        str,
        Field(max_length=1000),
        AfterValidator(lambda text: clean_text(text).strip()),
        Field(min_length=1),
    ]
    # All documents of the workspace if missing. Unknown ids are ignored.
    document_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)] | None = None
    mode: SearchMode = "hybrid"
    # Read the best candidates again with a slower, better model. Needs one that is set up.
    rerank: bool = False
    limit: Annotated[int, Field(ge=1, le=CANDIDATES)] = 10


class Placement(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rank: int
    score: float


class FoundChunk(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chunk_id: UUID
    document_id: UUID
    filename: str
    content: str
    heading_path: list[str]
    page_start: int
    page_end: int


class SearchHit(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chunk: FoundChunk
    score: float
    dense: Placement | None  # search by meaning
    sparse: Placement | None  # search by words
    rerank: Placement | None  # only if requested


class SearchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    hits: list[SearchHit]
    # Not processed yet, failed, or made with older settings.
    documents_not_searched: int


def get_embedder() -> Embedder:
    settings = get_settings()
    # Somebody is waiting, so it is better to fail than to try again for half a minute.
    client = InferenceClient(url=settings.inference_url, timeout_seconds=15, retry_delays=())
    return InferenceEmbedder(client, model=settings.embedding_model)


def get_reranker() -> Reranker | None:
    settings = get_settings()
    if not settings.reranker_model:
        return None
    # The default timeout is long enough for those who run the model on a CPU on purpose.
    client = InferenceClient(url=settings.inference_url, retry_delays=())
    return InferenceReranker(client, model=settings.reranker_model)


# POST, because questions are private and URLs end up in logs.
@router.post("/workspaces/{workspace_id}/search")
def search(
    membership: CurrentMembership,
    body: SearchRequest,
    db: DbSession,
    embedder: Annotated[Embedder, Depends(get_embedder)],
    reranker: Annotated[Reranker | None, Depends(get_reranker)],
) -> SearchResponse:
    """Find the parts of the documents that fit a question, by meaning and by words."""
    service = RetrievalService(
        session=db, embedder=embedder, reranker=reranker, config_hash=config_hash()
    )
    return SearchResponse.model_validate(
        service.search(
            workspace_id=membership.workspace_id,
            query=body.query,
            document_ids=body.document_ids,
            mode=body.mode,
            rerank=body.rerank,
            limit=body.limit,
        )
    )
