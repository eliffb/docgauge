"""What every language model provider offers. The rest of the code only knows this module."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Role = Literal["system", "user", "assistant"]
# The reasons of all providers mapped to the few the pipeline acts on.
# "length": cut off at max_output_tokens. "refusal": declined by the provider's safety checks.
FinishReason = Literal["stop", "length", "refusal", "other"]


@dataclass(frozen=True)
class TextPart:
    text: str


@dataclass(frozen=True)
class ImagePart:
    data: bytes
    mime_type: str


@dataclass(frozen=True)
class Message:
    role: Role
    parts: list[TextPart | ImagePart]

    @classmethod
    def text(cls, role: Role, text: str) -> "Message":
        return cls(role, [TextPart(text)])


@dataclass(frozen=True)
class GenerationRequest:
    model: str
    messages: list[Message]
    max_output_tokens: int
    temperature: float | None = None  # None: not sent, the model's default applies
    # Provider-specific fields, sent as they are. For example {"output_config": {"effort": "low"}}.
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GenerationResult:
    content: str
    served_model: str  # what the API says it ran, which may differ from the name asked for
    finish_reason: FinishReason
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: float
    time_to_first_token_ms: float | None  # only when streamed


@dataclass(frozen=True)
class StreamEvent:
    delta: str = ""
    result: GenerationResult | None = None  # only in the last event


class LLMProvider(Protocol):
    async def generate(self, request: GenerationRequest) -> GenerationResult: ...

    def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]: ...

    async def health_check(self) -> bool:
        """Whether the provider answers and has the model. Costs no tokens."""
        ...


class ProviderError(Exception):
    """A failure of the provider, in the same form for all of them."""

    retryable = False


class RateLimitedError(ProviderError):
    retryable = True


class ProviderUnavailableError(ProviderError):
    """Cannot be reached, overloaded or failing on its side."""

    retryable = True


class ContextTooLongError(ProviderError):
    """The prompt does not fit the model. Trying again with the same prompt will not help."""


class InvalidRequestError(ProviderError):
    """A setting the provider does not accept, an unknown model or a refused key."""


def split_system(messages: list[Message]) -> tuple[str | None, list[Message]]:
    """System messages may only come first. Returns their text and the other messages."""
    count = 0
    while count < len(messages) and messages[count].role == "system":
        count += 1
    rest = messages[count:]
    if any(message.role == "system" for message in rest):
        raise InvalidRequestError("System messages must come before all other messages")
    if not rest:
        raise InvalidRequestError("There must be at least one user message")
    texts = []
    for message in messages[:count]:
        for part in message.parts:
            if not isinstance(part, TextPart):
                raise InvalidRequestError("A system message can only contain text")
            texts.append(part.text)
    return ("\n\n".join(texts) if texts else None), rest
