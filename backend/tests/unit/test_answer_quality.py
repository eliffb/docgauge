"""Weak quotes, the context limit, the repair request and how answers are scored."""

from dataclasses import replace
from typing import Any, cast
from uuid import uuid4

import pytest

from app.modules.answering.citations import parse_answer
from app.modules.answering.context import Source
from app.modules.answering.pages import PageImages
from app.modules.answering.prompts import load_prompt
from app.modules.answering.service import AnswerService
from app.modules.evaluation.answers import AnswerResult, Scorer, summarize
from app.modules.evaluation.dataset import Evidence, Question
from app.modules.providers.llm.base import GenerationRequest, ImagePart, TextPart
from app.modules.providers.llm.config import ModelConfig
from app.modules.providers.llm.fake import FakeLLMProvider

KURUL = Source(
    label="S1",
    chunk_id=uuid4(),
    document_id=uuid4(),
    filename="kvkk.pdf",
    page_start=8,
    page_end=8,
    text="Kurulun yapısı\n\nKurul, dokuz üyeden oluşur ve üyeleri Meclis tarafından seçilir.",
)
OTHER = replace(
    KURUL, label="S2", chunk_id=uuid4(), page_start=3, page_end=3, text="Başka bir konu " * 40
)
MODEL = ModelConfig(id="fake", label="Fake", provider="fake", model="fake")
GOOD = 'Kurul dokuz üyeden oluşur [S1].\n---\n[S1] "Kurul, dokuz üyeden oluşur ve üyeleri Meclis"'
BAD = 'Kurul dokuz üyeden oluşur [S1].\n---\n[S1] "Kurul on iki üyeden oluşur"'


def service(provider: FakeLLMProvider, model: ModelConfig = MODEL) -> AnswerService:
    # Search and pages are not used by generate and fit.
    return AnswerService(
        retrieval=cast(Any, None),
        documents=cast(Any, None),
        provider=provider,
        model=model,
        prompt=load_prompt("answer-v2"),
    )


def test_a_heading_as_quote_is_verified_but_weak() -> None:
    heading = parse_answer('Dokuz [S1].\n---\n[S1] "Kurulun yapısı"', [KURUL]).citations[0]
    sentence = parse_answer(GOOD, [KURUL]).citations[0]

    assert heading.verified and heading.weak
    assert sentence.verified and not sentence.weak
    assert not parse_answer(BAD, [KURUL]).citations[0].weak  # unverified is not "weak"


def test_sources_that_do_not_fit_are_left_out_from_the_end() -> None:
    small = MODEL.model_copy(update={"context_tokens": 700, "max_output_tokens": 100})
    answers = service(FakeLLMProvider(), small)

    assert answers.fit("Kurul kaç üyeli?", [KURUL, OTHER]) == [KURUL]
    assert answers.fit("Kurul kaç üyeli?", [OTHER, KURUL]) == [OTHER]  # one always stays
    assert service(FakeLLMProvider()).fit("Kurul kaç üyeli?", [KURUL, OTHER]) == [KURUL, OTHER]


@pytest.mark.anyio
async def test_a_quote_that_is_not_found_is_asked_for_once_more() -> None:
    def answer(request: GenerationRequest) -> str:
        return BAD if len(request.messages) == 2 else GOOD

    provider = FakeLLMProvider(answer)
    result = await service(provider).generate("Kurul kaç üyeli?", [KURUL], repair=True)

    assert len(provider.requests) == 2
    assert [m.role for m in provider.requests[1].messages][-2:] == ["assistant", "user"]
    assert "S1" in provider.requests[1].messages[-1].parts[0].text  # type: ignore[union-attr]
    assert result.repaired
    assert result.citations[0].verified
    assert result.generation is not None
    first, second = BAD.split(), GOOD.split()
    assert result.generation.output_tokens is not None
    assert result.generation.output_tokens >= len(first) + len(second) - 4


@pytest.mark.anyio
async def test_a_worse_repair_keeps_the_first_answer() -> None:
    provider = FakeLLMProvider(lambda request: BAD if len(request.messages) == 2 else "NOT_FOUND")
    result = await service(provider).generate("Kurul kaç üyeli?", [KURUL], repair=True)

    assert result.repaired and result.found
    assert result.citations[0].problem == "quote_not_found"


@pytest.mark.anyio
async def test_no_repair_when_it_is_not_needed_or_not_asked() -> None:
    good = FakeLLMProvider(lambda _: GOOD)
    await service(good).generate("Kurul kaç üyeli?", [KURUL], repair=True)
    bad = FakeLLMProvider(lambda _: BAD)
    result = await service(bad).generate("Kurul kaç üyeli?", [KURUL])

    assert len(good.requests) == 1
    assert len(bad.requests) == 1
    assert not result.repaired


def question(id_: str, page: int | None) -> Question:
    if page is None:
        return Question(
            id=id_,
            split="dev",
            language="tr",
            type="unanswerable",
            question="Başka bir soru?",
            answer=None,
            answer_format="none",
            evidence=[],
            status="draft",
        )
    return Question(
        id=id_,
        split="dev",
        language="tr",
        type="fact",
        question="Kurul kaç üyeden oluşur?",
        answer="Dokuz.",
        answer_format="number",
        answer_keys=["9"],
        evidence=[Evidence(document="kvkk", page=page, quote="Kurul, dokuz üyeden oluşur")],
        status="draft",
    )


@pytest.mark.anyio
async def test_search_and_model_are_scored_apart() -> None:
    answers = service(FakeLLMProvider(lambda _: GOOD))
    grounded = await answers.generate("?", [KURUL])
    not_found = await service(FakeLLMProvider(lambda _: "NOT_FOUND")).generate("?", [KURUL])
    results = [
        AnswerResult(question("found", 8), grounded, 1.0),  # right page, cited
        AnswerResult(question("missed", 8), not_found, 2.0),  # right page, no answer
        AnswerResult(question("elsewhere", 30), grounded, 3.0),  # search missed the page
        AnswerResult(question("none", None), not_found, 4.0),  # rightly not found
    ]
    scorer = Scorer({"kvkk": KURUL.document_id})
    summary = summarize(results, scorer)

    assert [scorer.retrieved(r) for r in results[:3]] == [True, True, False]
    assert [scorer.grounded(r) for r in results[:3]] == [True, False, False]
    assert summary.answerable == 3
    assert summary.retrieved == pytest.approx(2 / 3)
    assert summary.grounded == pytest.approx(1 / 3)
    assert summary.grounded_if_retrieved == pytest.approx(1 / 2)
    assert summary.abstained == 1.0
    # Right but from a page without the answer: correct, not supported.
    assert [r.correct for r in results] == [True, False, True, None]
    assert summary.checked == 3
    assert summary.correct == pytest.approx(2 / 3)
    assert summary.supported == pytest.approx(1 / 3)
    assert summary.median_seconds == 2.5


def test_page_images_come_before_the_question() -> None:
    answers = service(FakeLLMProvider())
    with_image = replace(KURUL, page_images={8: b"\xff\xd8jpeg"})

    plain = answers.messages("Kurul kaç üyeli?", [KURUL])[1].parts
    parts = answers.messages("Kurul kaç üyeli?", [with_image, OTHER])[1].parts

    assert [type(part) for part in plain] == [TextPart]
    assert [type(part) for part in parts] == [TextPart, ImagePart, TextPart]
    assert parts[0] == TextPart("Image of S1, kvkk.pdf, page 8:")
    assert parts[1] == ImagePart(b"\xff\xd8jpeg", "image/jpeg")


def test_images_count_against_the_context() -> None:
    model = MODEL.model_copy(update={"context_tokens": 4096, "max_output_tokens": 1024})
    storage = cast(Any, None)
    text_only = service(FakeLLMProvider(), model)
    with_pages = AnswerService(
        retrieval=cast(Any, None),
        documents=cast(Any, None),
        provider=FakeLLMProvider(),
        model=model,
        pages=PageImages(storage=storage, documents=cast(Any, None), max_images=2),
    )
    other_page = replace(OTHER, page_start=4, page_end=4)

    assert text_only.fit("?", [KURUL, OTHER, other_page]) == [KURUL, OTHER, other_page]
    assert with_pages.fit("?", [KURUL, OTHER, other_page]) == [KURUL]


@pytest.mark.anyio
async def test_the_citing_fake_answers_with_a_verified_sentence_of_s1() -> None:
    from app.modules.providers.llm.config import build_provider

    cite = build_provider(MODEL.model_copy(update={"model": "cite"}))
    answers = service(cast(FakeLLMProvider, cite))

    answer = await answers.generate("Kurul kaç üyeli?", [KURUL, OTHER])
    nothing = await answers.generate("?", [replace(KURUL, text="Kurul")])
    wrapped = await answers.generate(
        "?", [replace(KURUL, text="Kira bildirimi otuz\ngün önce yapılır. Sonra")]
    )

    assert answer.found
    assert answer.text.endswith("[S1]")
    (citation,) = answer.citations
    assert citation.verified and not citation.weak
    assert citation.quote == "Kurul, dokuz üyeden oluşur ve üyeleri Meclis tarafından seçilir."
    assert not nothing.found
    assert wrapped.citations[0].quote == "Kira bildirimi otuz gün önce yapılır."
    assert wrapped.citations[0].verified


def test_a_quote_from_another_given_source_counts_for_that_source() -> None:
    output = 'Kurul dokuz üyeden oluşur [S2].\n---\n[S2] "Kurul, dokuz üyeden oluşur ve üyeleri"'

    (citation,) = parse_answer(output, [KURUL, OTHER]).citations

    assert citation.label == "S2" and citation.verified
    assert citation.found_in == "S1"
    assert citation.source is KURUL and citation.page == 8


def test_short_sentences_are_not_weak_but_headings_in_capitals_are() -> None:
    def weak(quote: str, text: str) -> bool:
        source = replace(KURUL, text=text)
        return parse_answer(f'X [S1].\n---\n[S1] "{quote}"', [source]).citations[0].weak

    assert not weak("Kurul, dokuz üyeden oluşur.", "Kurul, dokuz üyeden oluşur.")
    assert weak("KADRO LİSTESİ VE CETVELLER", "D SAYILI KADRO LİSTESİ VE CETVELLER")
