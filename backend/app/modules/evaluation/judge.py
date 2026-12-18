"""A language model grades an answer against the reference answer: the judge.

Answer keys (correctness.py) check the parts a right answer cannot leave out, but they cannot see
an answer that has the key and is still wrong ("not 30 days but 14"), nor grade a question
without keys. A judge reads the whole answer. It is trusted only as far as it agrees with a
person: see `calibrate` in the command line and Cohen's kappa in stats.py.

The judge gets the reference answer and is told not to use its own knowledge, so it compares
two texts instead of answering the question itself. A judge of another model family than the
graded model is better: a model tends to like its own way of writing.

judge-v2 adds the reader's rule that a question is answered in its own language: an answer in
another language is at most partial. A 7B judge did not apply it (ADR 20), so the default is
judge-v1 for the content and `language_rule` in code for the language.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, get_args

from app.modules.answering.prompts import Prompt
from app.modules.evaluation.dataset import Question
from app.modules.evaluation.language import answer_language
from app.modules.providers.llm.base import LLMProvider, Message
from app.modules.providers.llm.config import ModelConfig

JUDGE_PROMPT = "judge-v1"
Verdict = Literal["correct", "partial", "incorrect"]
VERDICTS: tuple[str, ...] = get_args(Verdict)
# The question's language, named for the judge (judge-v2); judge-v1 does not use it.
LANGUAGE_NAMES = {"tr": "Turkish", "en": "English"}
# The judge writes one line of JSON; a longer reason is cut by the output limit, not an error.
JUDGE_OUTPUT_TOKENS = 200

_MARKER = re.compile(r"\[S\d+(?:\s*[,;]\s*S\d+)*\]")
_JSON = re.compile(r"\{.*\}", re.DOTALL)
_WORD = re.compile(r"\b(correct|partial|incorrect)\b", re.IGNORECASE)


class JudgeError(Exception):
    """The judge's output has no verdict."""


@dataclass(frozen=True)
class Judgement:
    verdict: Verdict
    reason: str
    asked: bool  # False: decided without the judge (no answer at all)
    capped: bool = False  # True: right in content, but in another language than the question

    @property
    def correct(self) -> bool:
        """For a share: only a correct verdict counts, a partial answer is not right."""
        return self.verdict == "correct"


def parse_verdict(output: str) -> tuple[Verdict, str]:
    """The verdict and reason from the judge's output. JSON first; small models sometimes
    write text around it, or only the word."""
    found = _JSON.search(output)
    if found:
        try:
            data = json.loads(found.group())
        except ValueError:
            data = None
        if isinstance(data, Mapping):
            verdict = str(data.get("verdict", "")).strip().lower()
            if verdict in VERDICTS:
                return verdict, str(data.get("reason", "")).strip()  # type: ignore[return-value]
    words = {word.lower() for word in _WORD.findall(output)}
    if len(words) == 1:  # one verdict word and no other: unambiguous
        return words.pop(), output.strip()
    raise JudgeError(f"no verdict in: {output[:200]!r}")


def messages(prompt: Prompt, question: Question, answer: str) -> list[Message]:
    user = prompt.user.substitute(
        question=question.question,
        language=LANGUAGE_NAMES[question.language],
        reference=question.answer or "",
        # "[S1]" means nothing to the judge, and "1" could read as a number.
        answer=" ".join(_MARKER.sub(" ", answer).split()),
    )
    return [Message.text("system", prompt.system), Message.text("user", user)]


async def judge(
    provider: LLMProvider,
    model: ModelConfig,
    prompt: Prompt,
    question: Question,
    *,
    found: bool,
    text: str,
) -> Judgement:
    """Only for answerable questions: an unanswerable one is scored by abstaining."""
    if question.answer is None:
        raise ValueError(f"{question.id} has no reference answer")
    if not found or not text.strip():
        return Judgement("incorrect", "no answer", asked=False)
    request = model.request(messages(prompt, question, text), max_output_tokens=JUDGE_OUTPUT_TOKENS)
    generation = await provider.generate(request)
    verdict, reason = parse_verdict(generation.content)
    return Judgement(verdict, reason, asked=True)


def language_rule(judgement: Judgement, question: Question, text: str) -> Judgement:
    """A question is answered in its own language: an answer that is right but written in
    another language is partial. Partial and incorrect stay; an answer without a language of its
    own (a number, a name) passes."""
    language = answer_language(text)
    if judgement.verdict != "correct" or language is None or language == question.language:
        return judgement
    reason = f"answer in {LANGUAGE_NAMES[language]}, question in "
    reason += f"{LANGUAGE_NAMES[question.language]}; {judgement.reason}"
    return Judgement("partial", reason, judgement.asked, capped=True)


def judged_record(
    record: Mapping[str, Any], judgement: Judgement | None, *, seconds: float, error: str | None
) -> dict[str, Any]:
    """A line of a judged file: the item, the verdict, and enough to trace it."""
    return {
        "id": record["id"],
        "question_id": record.get("question_id", record["id"]),
        "verdict": judgement.verdict if judgement else None,
        "reason": judgement.reason if judgement else None,
        "asked": judgement.asked if judgement else True,
        "capped": judgement.capped if judgement else False,
        "seconds": round(seconds, 2),
        "error": error,
    }
