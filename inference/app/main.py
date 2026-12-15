"""A small internal service, so that the models are in memory once and not in every process.

It has no authentication: only the API and the worker may be able to reach it.
"""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, TypeAdapter

from app.models import Device, TextKind, load_embedding_model, load_reranker

MAX_TEXTS = 32
MAX_TEXT_CHARS = 8000

Text = Annotated[str, Field(min_length=1, max_length=MAX_TEXT_CHARS)]
Texts = Annotated[list[Text], Field(min_length=1, max_length=MAX_TEXTS)]


class EmbedRequest(BaseModel):
    texts: Texts
    # "query" for a question, "document" for the texts that are searched.
    kind: TextKind = "document"


class EmbedResponse(BaseModel):
    model: str  # vectors of different models or revisions must never be compared
    embeddings: list[list[float]]


class RerankRequest(BaseModel):
    query: Text
    texts: Texts


class RerankResponse(BaseModel):
    model: str
    scores: list[float]


class Health(BaseModel):
    embedding_model: str
    reranker_model: str | None
    device: Device


def create_app(
    embedding_model: str, reranker_model: str | None = None, *, device: Device = "cpu"
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # No request is answered before this is done, so /health also means "models loaded".
        cache_dir = os.environ.get("MODEL_CACHE_DIR")
        app.state.embedding = load_embedding_model(
            embedding_model, device=device, cache_dir=cache_dir
        )
        app.state.reranker = (
            load_reranker(reranker_model, device=device, cache_dir=cache_dir)
            if reranker_model
            else None
        )
        yield

    app = FastAPI(title="DocGauge inference", lifespan=lifespan)

    @app.get("/health")
    def health() -> Health:
        return Health(embedding_model=embedding_model, reranker_model=reranker_model, device=device)

    @app.post("/embed")
    def embed(body: EmbedRequest, request: Request) -> EmbedResponse:
        return EmbedResponse(
            model=embedding_model,
            embeddings=request.app.state.embedding.embed(body.texts, body.kind),
        )

    @app.post("/rerank")
    def rerank(body: RerankRequest, request: Request) -> RerankResponse:
        if request.app.state.reranker is None or reranker_model is None:
            raise HTTPException(404, "The service runs without a reranker")
        return RerankResponse(
            model=reranker_model,
            scores=request.app.state.reranker.score(body.query, body.texts),
        )

    return app


def from_environment() -> FastAPI:
    return create_app(
        os.environ["EMBEDDING_MODEL"],
        os.environ.get("RERANKER_MODEL") or None,
        device=TypeAdapter[Device](Device).validate_python(os.environ.get("DEVICE", "cpu")),
    )
