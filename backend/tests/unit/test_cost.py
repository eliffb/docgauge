from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.modules.answering.prompts import load_prompt
from app.modules.evaluation.cost import (
    Tokens,
    UnknownPriceError,
    ceiling_tokens,
    price,
    spent,
)
from app.modules.providers.llm.config import ModelConfig

PROMPT = load_prompt("answer-v2")
LOCAL = ModelConfig(
    id="local", label="Local", provider="openai_compatible", model="m", base_url="http://x/v1"
)
HOSTED = ModelConfig(
    id="hosted",
    label="Hosted",
    provider="openai_compatible",
    model="m",
    base_url="https://x/v1",
    hosted=True,
    input_usd_per_mtok=3.0,
    output_usd_per_mtok=15.0,
    max_output_tokens=1000,
)


def test_a_local_model_costs_nothing() -> None:
    assert price(LOCAL, Tokens(1_000_000, 1_000_000)) == 0
    assert spent(LOCAL, None, None, Decimal(5)) == 0


def test_a_price_is_rounded_up_to_a_hundredth_of_a_cent() -> None:
    assert price(HOSTED, Tokens(1_000_000, 0)) == Decimal("3.0000")
    assert price(HOSTED, Tokens(0, 1_000)) == Decimal("0.0150")
    # 3 tokens at $3 per million is $0.000009: still counted, as the smallest unit.
    assert price(HOSTED, Tokens(3, 0)) == Decimal("0.0001")


def test_a_hosted_model_without_prices_cannot_be_priced() -> None:
    unpriced = HOSTED.model_copy(update={"input_usd_per_mtok": None, "output_usd_per_mtok": None})

    with pytest.raises(UnknownPriceError):
        price(unpriced, Tokens(1, 1))


def test_prices_come_in_pairs() -> None:
    with pytest.raises(ValidationError, match="both prices"):
        ModelConfig(id="half", label="Half", provider="fake", model="x", input_usd_per_mtok=1)


def test_the_ceiling_grows_with_sources_and_images() -> None:
    few = ceiling_tokens(HOSTED, PROMPT, "Soru?", sources=1, pages=False, repair=False)
    many = ceiling_tokens(HOSTED, PROMPT, "Soru?", sources=5, pages=False, repair=False)
    pages = ceiling_tokens(HOSTED, PROMPT, "Soru?", sources=5, pages=True, repair=False)

    assert few.output == many.output == HOSTED.max_output_tokens
    assert few.input < many.input < pages.input


def test_the_ceiling_stays_inside_the_context_window() -> None:
    small = HOSTED.model_copy(update={"context_tokens": 4096})

    tokens = ceiling_tokens(small, PROMPT, "Soru?", sources=20, pages=False, repair=False)

    assert tokens.input + tokens.output == 4096


def test_a_repair_can_double_the_cost() -> None:
    once = ceiling_tokens(HOSTED, PROMPT, "Soru?", sources=5, pages=False, repair=False)
    twice = ceiling_tokens(HOSTED, PROMPT, "Soru?", sources=5, pages=False, repair=True)

    assert twice.output == 2 * once.output
    assert twice.input > 2 * once.input


def test_without_token_counts_a_question_counts_as_its_ceiling() -> None:
    ceiling = Decimal("0.0420")

    assert spent(HOSTED, None, 10, ceiling) == ceiling
    assert spent(HOSTED, 1_000, 100, ceiling) == Decimal("0.0045")
