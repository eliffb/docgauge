"""The same contract for every provider, with recorded responses (tests/fixtures/llm)."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx2
import pytest

from app.modules.providers.llm.anthropic import AnthropicProvider
from app.modules.providers.llm.base import (
    ContextTooLongError,
    GenerationRequest,
    GenerationResult,
    ImagePart,
    InvalidRequestError,
    LLMProvider,
    Message,
    ProviderError,
    ProviderUnavailableError,
    RateLimitedError,
    TextPart,
)
from app.modules.providers.llm.fake import FakeLLMProvider
from app.modules.providers.llm.openai_compatible import OpenAICompatibleProvider

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parents[1] / "fixtures" / "llm"
ANSWER = "The capital of Turkey is Ankara."
QUESTION = [
    Message.text("system", "Answer in one short sentence."),
    Message.text("user", "What is the capital of Turkey?"),
]
COUNT = [Message.text("user", "Count from 1 to 5.")]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Replay(httpx2.AsyncBaseTransport):
    """Answers with one recorded response and keeps what was sent."""

    def __init__(self, provider: str, name: str, status: int = 200) -> None:
        self._path = FIXTURES / provider / name
        self._status = status
        self.requests: list[httpx2.Request] = []

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        await request.aread()
        self.requests.append(request)
        stream = self._path.suffix == ".sse"
        return httpx2.Response(
            self._status,
            content=self._path.read_bytes(),
            headers={"content-type": "text/event-stream" if stream else "application/json"},
        )

    def body(self) -> dict[str, object]:
        result: dict[str, object] = json.loads(self.requests[-1].content)
        return result


class Refused(httpx2.AsyncBaseTransport):
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("Connection refused", request=request)


@dataclass(frozen=True)
class Recorded:
    name: str
    model: str
    make: Callable[[httpx2.AsyncBaseTransport], LLMProvider]
    # Recorded responses only answer the request they were recorded for.
    errors: dict[type[ProviderError], tuple[str, int]]


RECORDED = [
    Recorded(
        "openai_compatible",
        "qwen2.5:0.5b",
        lambda transport: OpenAICompatibleProvider(
            base_url="http://ollama.test/v1", model="qwen2.5:0.5b", transport=transport
        ),
        {
            RateLimitedError: ("rate_limited.json", 429),
            ProviderUnavailableError: ("unavailable.json", 503),
            ContextTooLongError: ("context_too_long.json", 400),
            InvalidRequestError: ("not_found.json", 404),
        },
    ),
    Recorded(
        "anthropic",
        "claude-opus-5-5",
        lambda transport: AnthropicProvider(
            model="claude-opus-5-5", api_key="test-key", transport=transport
        ),
        {
            RateLimitedError: ("rate_limited.json", 429),
            ProviderUnavailableError: ("unavailable.json", 529),
            ContextTooLongError: ("context_too_long.json", 400),
            InvalidRequestError: ("not_found.json", 404),
        },
    ),
]


def recorded(name: str) -> pytest.MarkDecorator:
    return pytest.mark.parametrize("spec", RECORDED, ids=[spec.name for spec in RECORDED])


def request(model: str, messages: list[Message], max_output_tokens: int = 40) -> GenerationRequest:
    return GenerationRequest(model=model, messages=messages, max_output_tokens=max_output_tokens)


async def streamed(provider: LLMProvider, req: GenerationRequest) -> tuple[str, GenerationResult]:
    deltas: list[str] = []
    results: list[GenerationResult] = []
    async for event in provider.stream(req):
        assert results == [], "the result must be the last event"
        if event.result is not None:
            results.append(event.result)
        else:
            deltas.append(event.delta)
    assert len(results) == 1
    return "".join(deltas), results[0]


# A provider and the request that its responses answer: every recorded one, and the fake.
Case = tuple[Callable[[str], LLMProvider], str]


def cases() -> list[pytest.ParameterSet]:
    result = [
        pytest.param(
            (lambda file, spec=spec: spec.make(Replay(spec.name, file)), spec.model), id=spec.name
        )
        for spec in RECORDED
    ]
    fake_answers = {"answer": ANSWER, "length": "Sure! Here's the count from 1 to 5: 1, 2, 3"}
    result.append(
        pytest.param(
            (
                lambda file: FakeLLMProvider(
                    lambda _: fake_answers["length" if "length" in file else "answer"]
                ),
                "fake",
            ),
            id="fake",
        )
    )
    return result


@pytest.mark.parametrize("case", cases())
async def test_an_answer_has_its_text_model_and_tokens(case: Case) -> None:
    make, model = case
    result = await make("answer.json").generate(request(model, QUESTION))

    assert result.content == ANSWER
    assert result.served_model == model
    assert result.finish_reason == "stop"
    assert result.input_tokens is not None and result.input_tokens > 0
    assert result.output_tokens is not None and result.output_tokens > 0
    assert result.latency_ms >= 0
    assert result.time_to_first_token_ms is None


@pytest.mark.parametrize("case", cases())
async def test_a_streamed_answer_ends_with_the_whole_result(case: Case) -> None:
    make, model = case
    text, result = await streamed(make("stream.sse"), request(model, QUESTION))

    assert text == result.content == ANSWER
    assert result.served_model == model
    assert result.finish_reason == "stop"
    assert result.output_tokens is not None and result.output_tokens > 0
    assert result.time_to_first_token_ms is not None
    assert result.time_to_first_token_ms <= result.latency_ms


@pytest.mark.parametrize("case", cases())
async def test_an_answer_cut_off_by_the_limit_says_so(case: Case) -> None:
    make, model = case
    answer = await make("answer_length.json").generate(request(model, COUNT, 8))
    text, streamed_result = await streamed(make("stream_length.sse"), request(model, COUNT, 8))

    assert answer.finish_reason == streamed_result.finish_reason == "length"
    assert answer.content
    assert text == streamed_result.content


@recorded("errors")
@pytest.mark.parametrize(
    "error", [RateLimitedError, ProviderUnavailableError, ContextTooLongError, InvalidRequestError]
)
async def test_errors_have_the_same_types_for_every_provider(
    spec: Recorded, error: type[ProviderError]
) -> None:
    file, status = spec.errors[error]
    with pytest.raises(error):
        await spec.make(Replay(spec.name, file, status)).generate(request(spec.model, QUESTION))
    with pytest.raises(error):
        await streamed(spec.make(Replay(spec.name, file, status)), request(spec.model, QUESTION))


def test_only_rate_limits_and_outages_are_worth_trying_again() -> None:
    assert RateLimitedError.retryable
    assert ProviderUnavailableError.retryable
    assert not ContextTooLongError.retryable
    assert not InvalidRequestError.retryable


@recorded("refused")
async def test_a_provider_that_cannot_be_reached_is_unavailable(spec: Recorded) -> None:
    provider = spec.make(Refused())

    with pytest.raises(ProviderUnavailableError):
        await provider.generate(request(spec.model, QUESTION))
    with pytest.raises(ProviderUnavailableError):
        await streamed(provider, request(spec.model, QUESTION))
    assert await provider.health_check() is False


async def test_health_checks_look_for_the_model() -> None:
    ollama = Replay("openai_compatible", "models.json")
    assert await RECORDED[0].make(ollama).health_check()
    assert ollama.requests[0].url.path == "/v1/models"
    missing = OpenAICompatibleProvider(
        base_url="http://ollama.test/v1", model="qwen3:4b", transport=ollama
    )
    assert not await missing.health_check()
    untagged = OpenAICompatibleProvider(
        base_url="http://ollama.test/v1", model="llama3", transport=ollama
    )
    assert await untagged.health_check()  # listed as llama3:latest

    claude = Replay("anthropic", "model.json")
    assert await RECORDED[1].make(claude).health_check()
    assert claude.requests[0].url.path == "/v1/models/claude-opus-5-5"
    assert not await RECORDED[1].make(Replay("anthropic", "not_found.json", 404)).health_check()


async def test_system_messages_must_come_first() -> None:
    late = [Message.text("user", "Hi"), Message.text("system", "Be brief.")]
    for spec in RECORDED:
        transport = Replay(spec.name, "answer.json")
        with pytest.raises(InvalidRequestError):
            await spec.make(transport).generate(request(spec.model, late))
        assert transport.requests == []  # refused before anything was sent


PNG = b"\x89PNG\r\n\x1a\nfake"
WITH_IMAGE = [
    Message.text("system", "Answer in one short sentence."),
    Message("user", [ImagePart(PNG, "image/png"), TextPart("What is on this page?")]),
]


async def test_the_chat_completions_request() -> None:
    transport = Replay("openai_compatible", "answer.json")
    provider = RECORDED[0].make(transport)
    req = GenerationRequest(
        model="qwen2.5:0.5b",
        messages=WITH_IMAGE,
        max_output_tokens=40,
        temperature=0,
        extra={"seed": 7},
    )
    await provider.generate(req)

    assert transport.requests[0].url.path == "/v1/chat/completions"
    assert transport.body() == {
        "model": "qwen2.5:0.5b",
        "messages": [
            {"role": "system", "content": "Answer in one short sentence."},
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": "data:image/png;base64,iVBORw0KGgpmYWtl"},
                    },
                    {"type": "text", "text": "What is on this page?"},
                ],
            },
        ],
        "max_tokens": 40,
        "temperature": 0,
        "seed": 7,
    }

    stream = Replay("openai_compatible", "stream.sse")
    await streamed(RECORDED[0].make(stream), request("qwen2.5:0.5b", QUESTION))
    body = stream.body()
    assert body["messages"] == [
        {"role": "system", "content": "Answer in one short sentence."},
        {"role": "user", "content": "What is the capital of Turkey?"},
    ]
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}
    assert "temperature" not in body


async def test_the_messages_request() -> None:
    transport = Replay("anthropic", "answer.json")
    provider = RECORDED[1].make(transport)
    req = GenerationRequest(
        model="claude-opus-5-5",
        messages=WITH_IMAGE,
        max_output_tokens=40,
        extra={"output_config": {"effort": "low"}},
    )
    await provider.generate(req)

    sent = transport.requests[0]
    assert sent.url.path == "/v1/messages"
    assert sent.headers["anthropic-version"]
    assert "test-key" in (sent.headers.get("authorization", "") + sent.headers.get("x-api-key", ""))
    assert transport.body() == {
        "model": "claude-opus-5-5",
        "max_tokens": 40,
        "system": "Answer in one short sentence.",
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/png",
                            "data": "iVBORw0KGgpmYWtl",
                        },
                    },
                    {"type": "text", "text": "What is on this page?"},
                ],
            }
        ],
        "output_config": {"effort": "low"},
    }


async def test_a_temperature_is_refused_before_claude_is_asked() -> None:
    transport = Replay("anthropic", "answer.json")
    req = GenerationRequest(
        model="claude-opus-5-5", messages=QUESTION, max_output_tokens=40, temperature=0.2
    )
    with pytest.raises(InvalidRequestError, match="temperature"):
        await RECORDED[1].make(transport).generate(req)
    assert transport.requests == []


async def test_the_fake_keeps_the_requests_and_cuts_long_answers() -> None:
    fake = FakeLLMProvider()
    result = await fake.generate(request("fake", [Message.text("user", "one two three")], 2))

    assert (result.content, result.finish_reason, result.output_tokens) == ("one two", "length", 2)
    assert fake.requests[0].messages[0].parts == [TextPart("one two three")]
    assert await fake.health_check()


async def test_the_fake_keeps_line_breaks() -> None:
    text = 'Dokuz [S1].\n---\n[S1] "dokuz üye"'
    fake = FakeLLMProvider(lambda _: text)
    answer = await fake.generate(request("fake", COUNT))
    deltas, result = await streamed(fake, request("fake", COUNT))

    assert answer.content == deltas == result.content == text
