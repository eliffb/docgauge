"""Which models the server offers. They come from its settings, never from a user (SSRF)."""

import os
from collections.abc import Mapping
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.providers.llm.base import GenerationRequest, LLMProvider, Message

ProviderName = Literal["openai_compatible", "anthropic", "fake"]


class ModelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")  # the name in the API
    label: str = Field(min_length=1, max_length=80)
    provider: ProviderName
    model: str = Field(min_length=1)  # the provider's name for it, for example qwen3:4b
    base_url: str | None = None
    # The NAME of the environment variable that holds the key, so that the key itself never
    # appears in settings, logs or the database.
    api_key_env: str | None = Field(default=None, pattern=r"^[A-Z_][A-Z0-9_]*$")
    # For an openai_compatible model on another company's server. See is_hosted.
    hosted: bool = False
    # Reads images: only such a model can be given the pages themselves (multimodal mode).
    vision: bool = False
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_output_tokens: int = Field(default=1024, gt=0)
    # How many tokens the model reads and writes together. Ollama cuts a longer prompt from the
    # start without an error, so the system prompt would be lost: sources are left out instead.
    # Must match the server, for Ollama OLLAMA_CONTEXT_LENGTH (default 4096).
    context_tokens: int | None = Field(default=None, gt=0)
    # US dollars per million tokens, for the cost estimate and budget of experiments. Only for a
    # hosted model: a local one costs nothing per token. A hosted model without prices cannot be
    # run in an experiment, since its cost could not be held to a budget.
    input_usd_per_mtok: float | None = Field(default=None, ge=0)
    output_usd_per_mtok: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check_provider_settings(self) -> Self:
        if (self.input_usd_per_mtok is None) != (self.output_usd_per_mtok is None):
            raise ValueError(f"{self.id}: give both prices, input and output, or neither")
        if self.provider == "openai_compatible" and not self.base_url:
            raise ValueError(f"{self.id}: an openai_compatible model needs a base_url")
        if self.provider == "anthropic":
            if not self.api_key_env:
                raise ValueError(f"{self.id}: an anthropic model needs api_key_env")
            if self.temperature is not None:
                # Refused by the API on every model. Better to fail here than on each question.
                raise ValueError(f"{self.id}: anthropic models do not accept a temperature")
        return self

    @property
    def is_hosted(self) -> bool:
        """Whether document text leaves the server. The web app says so before it is sent."""
        return self.hosted or self.provider == "anthropic"

    def request(
        self, messages: list[Message], max_output_tokens: int | None = None
    ) -> GenerationRequest:
        return GenerationRequest(
            model=self.model,
            messages=messages,
            max_output_tokens=max_output_tokens or self.max_output_tokens,
            temperature=self.temperature,
        )


def check_unique(models: list[ModelConfig]) -> list[ModelConfig]:
    ids = [model.id for model in models]
    duplicates = sorted({model_id for model_id in ids if ids.count(model_id) > 1})
    if duplicates:
        raise ValueError(f"Model ids must be unique: {', '.join(duplicates)}")
    return models


class MissingApiKeyError(Exception):
    pass


def build_provider(config: ModelConfig, environ: Mapping[str, str] = os.environ) -> LLMProvider:
    """Imports each SDK only when a model needs it."""
    api_key = None
    if config.api_key_env:
        api_key = environ.get(config.api_key_env)
        if not api_key:
            raise MissingApiKeyError(f"{config.id}: {config.api_key_env} is not set")
    if config.provider == "anthropic":
        from app.modules.providers.llm.anthropic import AnthropicProvider

        assert api_key is not None  # checked by ModelConfig  # noqa: S101
        return AnthropicProvider(model=config.model, api_key=api_key, base_url=config.base_url)
    if config.provider == "openai_compatible":
        from app.modules.providers.llm.openai_compatible import OpenAICompatibleProvider

        assert config.base_url is not None  # checked by ModelConfig  # noqa: S101
        return OpenAICompatibleProvider(
            base_url=config.base_url, model=config.model, api_key=api_key
        )
    from app.modules.providers.llm.fake import (
        FakeLLMProvider,
        cite_first_source,
        last_user_text,
    )

    # "cite" answers from its sources, any other name repeats the question.
    answer = cite_first_source if config.model == "cite" else last_user_text
    return FakeLLMProvider(answer, model=config.model)
