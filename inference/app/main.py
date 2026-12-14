"""A small internal service, so that the model is in memory once and not in every process.

It has no authentication: only the API and the worker may be able to reach it.
"""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, Request
from pydantic import BaseModel, Field

from app.models import EmbeddingModel, load_model

MAX_TEXTS = 32
MAX_TEXT_CHARS = 8000


class EmbedRequest(BaseModel):
    texts: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=MAX_TEXT_CHARS)]],
        Field(min_length=1, max_length=MAX_TEXTS),
    ]


class EmbedResponse(BaseModel):
    model: str  # vectors of different models or revisions must never be compared
    embeddings: list[list[float]]


class Health(BaseModel):
    model: str


def create_app(model_id: str) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # No request is answered before this is done, so /health also means "model loaded".
        app.state.model = load_model(model_id, cache_dir=os.environ.get("MODEL_CACHE_DIR"))
        yield

    app = FastAPI(title="DocGauge inference", lifespan=lifespan)

    @app.get("/health")
    def health() -> Health:
        return Health(model=model_id)

    @app.post("/embed")
    def embed(body: EmbedRequest, request: Request) -> EmbedResponse:
        model: EmbeddingModel = request.app.state.model
        return EmbedResponse(model=model_id, embeddings=model.embed(body.texts))

    return app


def from_environment() -> FastAPI:
    return create_app(os.environ["EMBEDDING_MODEL"])
