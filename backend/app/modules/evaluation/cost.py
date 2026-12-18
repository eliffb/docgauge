"""What a question costs with a hosted model: estimated before an experiment, counted during it.

The estimate is a ceiling for one question, not an average: every source is as long as it can
be and the model writes until its output limit. The real cost is usually much lower. An
experiment estimates with the ceiling and, while it runs, never starts a question whose ceiling
would take it over its budget, so the budget holds as long as a question stays under its
ceiling.

A local model costs nothing per token; its cost is the electricity and the hardware, which are
not counted here.
"""

from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal

from app.modules.answering.pages import MAX_IMAGES
from app.modules.answering.prompts import Prompt
from app.modules.answering.service import CHARS_PER_TOKEN, IMAGE_TOKENS
from app.modules.documents import chunker
from app.modules.providers.llm.config import ModelConfig

# A source is a chunk, but a chunk that spans two pages is given with both page texts.
SOURCE_CHARS = 2 * chunker.MAX_CHARS
# A whole page, as the oracle control gives it: a dense page of a report or a law.
PAGE_CHARS = 8000
# Labels, file names and page numbers around each source.
SOURCE_OVERHEAD_CHARS = 100
MILLION = Decimal(1_000_000)
CENT = Decimal("0.0001")  # costs are kept to a hundredth of a cent


class UnknownPriceError(Exception):
    """A hosted model without prices: its cost could not be held to a budget."""


@dataclass(frozen=True)
class Tokens:
    input: int
    output: int


def is_free(model: ModelConfig) -> bool:
    return not model.is_hosted


def check_price(model: ModelConfig) -> None:
    if model.is_hosted and (model.input_usd_per_mtok is None or model.output_usd_per_mtok is None):
        raise UnknownPriceError(
            f"{model.id} is a hosted model without input_usd_per_mtok and output_usd_per_mtok"
        )


def ceiling_tokens(
    model: ModelConfig,
    prompt: Prompt,
    question: str,
    *,
    sources: int,
    pages: bool,
    repair: bool,
    source_chars: int = SOURCE_CHARS,
) -> Tokens:
    """The most tokens one question can take."""
    template = len(prompt.system) + len(prompt.user.template)
    characters = template + len(question) + sources * (source_chars + SOURCE_OVERHEAD_CHARS)
    input_tokens = characters // CHARS_PER_TOKEN + 1
    if pages:
        input_tokens += min(sources * 2, MAX_IMAGES) * IMAGE_TOKENS
    if model.context_tokens is not None:
        # The answer service leaves sources out until the prompt fits.
        input_tokens = min(input_tokens, model.context_tokens - model.max_output_tokens)
    output_tokens = model.max_output_tokens
    if repair:
        # The second request has the first one, its answer and the repair request in it.
        input_tokens = 2 * input_tokens + output_tokens + 100
        output_tokens *= 2
    return Tokens(input_tokens, output_tokens)


def price(model: ModelConfig, tokens: Tokens) -> Decimal:
    """In US dollars, rounded up to a hundredth of a cent."""
    if is_free(model):
        return Decimal(0)
    check_price(model)
    assert model.input_usd_per_mtok is not None  # noqa: S101 - check_price
    assert model.output_usd_per_mtok is not None  # noqa: S101
    usd = (
        Decimal(tokens.input) * Decimal(str(model.input_usd_per_mtok))
        + Decimal(tokens.output) * Decimal(str(model.output_usd_per_mtok))
    ) / MILLION
    return usd.quantize(CENT, rounding=ROUND_CEILING)


def spent(
    model: ModelConfig, input_tokens: int | None, output_tokens: int | None, ceiling: Decimal
) -> Decimal:
    """What a finished question is counted as. When the provider did not say how many tokens
    it used (an error, a time-out), the ceiling: a call that failed late may still be billed.
    """
    if is_free(model):
        return Decimal(0)
    if input_tokens is None or output_tokens is None:
        return ceiling
    return price(model, Tokens(input_tokens, output_tokens))
