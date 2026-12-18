import time

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import CurrentUser
from app.config import get_settings
from app.core.exceptions import ModelNotFoundError
from app.modules.providers.llm.config import (
    MissingApiKeyError,
    ModelConfig,
    ProviderName,
    build_provider,
)

router = APIRouter(tags=["models"])


class ModelSummary(BaseModel):
    id: str
    label: str
    provider: ProviderName
    model: str
    # Whether document text is sent to another company when this model answers.
    hosted: bool
    # Whether it can be given images of the pages (multimodal mode).
    vision: bool


class ModelList(BaseModel):
    items: list[ModelSummary]


class ModelHealth(BaseModel):
    id: str
    available: bool
    latency_ms: float


def find_model(model_id: str) -> ModelConfig:
    for config in get_settings().llm_models:
        if config.id == model_id:
            return config
    raise ModelNotFoundError


@router.get("/models")
def list_models(_: CurrentUser) -> ModelList:
    """The language models this installation can answer with, from its settings."""
    return ModelList(
        items=[
            ModelSummary(
                id=config.id,
                label=config.label,
                provider=config.provider,
                model=config.model,
                hosted=config.is_hosted,
                vision=config.vision,
            )
            for config in get_settings().llm_models
        ]
    )


@router.post("/models/{model_id}/health")
async def check_model(model_id: str, _: CurrentUser) -> ModelHealth:
    """Whether the provider answers and has the model. Uses no tokens."""
    config = find_model(model_id)
    started = time.perf_counter()
    try:
        available = await build_provider(config).health_check()
    except MissingApiKeyError:
        available = False
    return ModelHealth(
        id=config.id, available=available, latency_ms=(time.perf_counter() - started) * 1000
    )
