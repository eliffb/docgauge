"""Claude models through the Anthropic Messages API, with the official SDK."""

import base64
import time
from collections.abc import AsyncIterator
from typing import Any

import anthropic
import httpx2

from app.modules.providers.llm.base import (
    ContextTooLongError,
    FinishReason,
    GenerationRequest,
    GenerationResult,
    ImagePart,
    InvalidRequestError,
    Message,
    ProviderError,
    ProviderUnavailableError,
    RateLimitedError,
    StreamEvent,
    split_system,
)

TIMEOUT_SECONDS = 300

FINISH_REASONS: dict[str, FinishReason] = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "refusal": "refusal",
}


class AnthropicProvider:
    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        base_url: str | None = None,
        timeout_seconds: float = TIMEOUT_SECONDS,
        transport: httpx2.AsyncBaseTransport | None = None,  # only for tests
    ) -> None:
        self._model = model
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout_seconds,
            # Whether to try again is decided in one place for all providers: errors say whether
            # it may help (ProviderError.retryable).
            max_retries=0,
            http_client=anthropic.DefaultAsyncHttpxClient(transport=transport)
            if transport
            else None,
        )

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        started = time.perf_counter()
        try:
            message = await self._client.messages.create(**_params(request))
        except anthropic.APIError as exc:
            raise _error(exc) from exc
        return _result(message, started, first_token_ms=None)

    async def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]:
        started = time.perf_counter()
        first_token_ms: float | None = None
        try:
            async with self._client.messages.stream(**_params(request)) as stream:
                async for text in stream.text_stream:
                    if first_token_ms is None:
                        first_token_ms = (time.perf_counter() - started) * 1000
                    yield StreamEvent(delta=text)
                message = await stream.get_final_message()
        except anthropic.APIError as exc:
            raise _error(exc) from exc
        yield StreamEvent(result=_result(message, started, first_token_ms))

    async def health_check(self) -> bool:
        try:
            await self._client.models.retrieve(self._model)
        except anthropic.APIError:
            return False
        return True


def _params(request: GenerationRequest) -> dict[str, Any]:
    if request.temperature is not None:
        # The API version of this SDK rejects sampling settings on every model.
        raise InvalidRequestError("Anthropic models do not accept a temperature")
    system, rest = split_system(request.messages)
    params: dict[str, Any] = {
        "model": request.model,
        "max_tokens": request.max_output_tokens,
        "messages": [{"role": message.role, "content": _content(message)} for message in rest],
    }
    if system is not None:
        params["system"] = system
    if request.extra:
        # Merged into the request body, also for fields that this SDK version does not know.
        params["extra_body"] = request.extra
    return params


def _content(message: Message) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = []
    for part in message.parts:
        if isinstance(part, ImagePart):
            data = base64.b64encode(part.data).decode("ascii")
            source = {"type": "base64", "media_type": part.mime_type, "data": data}
            content.append({"type": "image", "source": source})
        else:
            content.append({"type": "text", "text": part.text})
    return content


def _result(
    message: anthropic.types.Message, started: float, first_token_ms: float | None
) -> GenerationResult:
    # Current models may think first. Only the text blocks are the answer.
    text = "".join(block.text for block in message.content if block.type == "text")
    return GenerationResult(
        content=text,
        served_model=message.model,
        finish_reason=FINISH_REASONS.get(message.stop_reason or "", "other"),
        input_tokens=message.usage.input_tokens,
        output_tokens=message.usage.output_tokens,
        latency_ms=(time.perf_counter() - started) * 1000,
        time_to_first_token_ms=first_token_ms,
    )


def _error(exc: anthropic.APIError) -> ProviderError:
    message = str(exc)
    if isinstance(exc, anthropic.RateLimitError):
        return RateLimitedError(message)
    if isinstance(exc, anthropic.APIConnectionError):  # also a timeout
        return ProviderUnavailableError(message)
    if isinstance(exc, anthropic.APIStatusError):
        if exc.status_code >= 500:  # also 529, overloaded
            return ProviderUnavailableError(message)
        if exc.status_code == 413 or "prompt is too long" in message:
            return ContextTooLongError(message)
    return InvalidRequestError(message)
