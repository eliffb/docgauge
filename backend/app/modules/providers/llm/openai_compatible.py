"""Chat Completions API: OpenAI, and the servers that copy it (Ollama, vLLM)."""

import base64
import json
import time
from collections.abc import AsyncIterator
from typing import Any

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
    TextPart,
    split_system,
)

# A long answer of a local model on a CPU can take minutes. Streaming shows progress meanwhile.
TIMEOUT_SECONDS = 300
CONNECT_TIMEOUT_SECONDS = 5

FINISH_REASONS: dict[str, FinishReason] = {
    "stop": "stop",
    "length": "length",
    "content_filter": "refusal",
}


class OpenAICompatibleProvider:
    def __init__(
        self,
        *,
        base_url: str,  # up to and including /v1
        model: str,
        api_key: str | None = None,  # Ollama needs none
        timeout_seconds: float = TIMEOUT_SECONDS,
        transport: httpx2.AsyncBaseTransport | None = None,  # only for tests
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._timeout = httpx2.Timeout(timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS)
        self._transport = transport

    def _client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            base_url=self._base_url,
            headers=self._headers,
            timeout=self._timeout,
            transport=self._transport,
        )

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        body = _body(request, stream=False)
        started = time.perf_counter()
        try:
            async with self._client() as client:
                response = await client.post("/chat/completions", json=body)
        except httpx2.TransportError as exc:
            raise ProviderUnavailableError(str(exc) or type(exc).__name__) from exc
        if response.status_code != 200:
            raise _error(response.status_code, response.content)
        answer = response.json()
        choice = answer["choices"][0]
        usage = answer.get("usage") or {}
        return GenerationResult(
            content=choice["message"].get("content") or "",
            served_model=answer.get("model", request.model),
            finish_reason=FINISH_REASONS.get(choice.get("finish_reason"), "other"),
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            latency_ms=(time.perf_counter() - started) * 1000,
            time_to_first_token_ms=None,
        )

    async def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]:
        body = _body(request, stream=True)
        started = time.perf_counter()
        first_token_ms: float | None = None
        parts: list[str] = []
        served_model = request.model
        finish: FinishReason = "other"
        usage: dict[str, Any] = {}
        try:
            async with (
                self._client() as client,
                client.stream("POST", "/chat/completions", json=body) as response,
            ):
                if response.status_code != 200:
                    raise _error(response.status_code, await response.aread())
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue  # empty lines between events, comments
                    data = line.removeprefix("data:").strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    if "error" in chunk:  # failed after the answer had begun
                        raise ProviderUnavailableError(str(chunk["error"]))
                    served_model = chunk.get("model", served_model)
                    usage = chunk.get("usage") or usage
                    for choice in chunk.get("choices", []):
                        if choice.get("finish_reason"):
                            finish = FINISH_REASONS.get(choice["finish_reason"], "other")
                        delta = (choice.get("delta") or {}).get("content")
                        if delta:
                            if first_token_ms is None:
                                first_token_ms = (time.perf_counter() - started) * 1000
                            parts.append(delta)
                            yield StreamEvent(delta=delta)
        except httpx2.TransportError as exc:
            raise ProviderUnavailableError(str(exc) or type(exc).__name__) from exc
        yield StreamEvent(
            result=GenerationResult(
                content="".join(parts),
                served_model=served_model,
                finish_reason=finish,
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
                latency_ms=(time.perf_counter() - started) * 1000,
                time_to_first_token_ms=first_token_ms,
            )
        )

    async def health_check(self) -> bool:
        try:
            async with self._client() as client:
                response = await client.get("/models")
        except httpx2.TransportError:
            return False
        if response.status_code != 200:
            return False
        # Ollama lists "name:latest" for a model that was created or pulled as "name".
        names = {self._model, f"{self._model}:latest"}
        return any(model.get("id") in names for model in response.json().get("data", []))


def _body(request: GenerationRequest, *, stream: bool) -> dict[str, Any]:
    system, rest = split_system(request.messages)
    messages: list[dict[str, Any]] = []
    if system is not None:
        messages.append({"role": "system", "content": system})
    messages += [{"role": message.role, "content": _content(message)} for message in rest]
    body: dict[str, Any] = {
        "model": request.model,
        "messages": messages,
        "max_tokens": request.max_output_tokens,
    }
    if request.temperature is not None:
        body["temperature"] = request.temperature
    if stream:
        # Without this the token counts are missing from a streamed answer.
        body |= {"stream": True, "stream_options": {"include_usage": True}}
    return body | request.extra


def _content(message: Message) -> str | list[dict[str, Any]]:
    if all(isinstance(part, TextPart) for part in message.parts):
        return "".join(part.text for part in message.parts if isinstance(part, TextPart))
    content: list[dict[str, Any]] = []
    for part in message.parts:
        if isinstance(part, ImagePart):
            data = base64.b64encode(part.data).decode("ascii")
            url = f"data:{part.mime_type};base64,{data}"
            content.append({"type": "image_url", "image_url": {"url": url}})
        else:
            content.append({"type": "text", "text": part.text})
    return content


def _error(status: int, body: bytes) -> ProviderError:
    try:
        error = json.loads(body).get("error") or {}
    except (ValueError, AttributeError):
        error = {}
    if not isinstance(error, dict):
        error = {"message": str(error)}
    message = f"{status}: {error.get('message') or body[:200].decode(errors='replace')}"
    if status == 429:
        return RateLimitedError(message)
    if status >= 500:
        return ProviderUnavailableError(message)
    if error.get("code") == "context_length_exceeded":
        return ContextTooLongError(message)
    return InvalidRequestError(message)
