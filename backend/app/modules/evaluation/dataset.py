"""Evaluation datasets: documents with a source and questions whose evidence is page + quote.

A dataset is a directory with two files:

- documents.json: where each PDF comes from, its checksum and licence. PDFs are never committed.
- questions.jsonl: one question per line.

Evidence is a page number and a quote instead of a chunk id, so that a dataset stays valid when
the chunking changes.
"""

import json
from collections import Counter
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.evaluation.correctness import missing_keys

DOCUMENTS_FILE = "documents.json"
QUESTIONS_FILE = "questions.jsonl"

Language = Literal["tr", "en"]
# What the model is given. retrieval: what the search finds, the normal setting. The other two
# are controls: closed_book gives nothing (does the model know the answers by heart?), oracle
# gives the pages with the answer (is a wrong answer the search's fault or the model's?).
Context = Literal["retrieval", "closed_book", "oracle"]
Slug = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")]


class _Strict(BaseModel):
    # A typo in a field name must fail, not silently drop the field.
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceDocument(_Strict):
    id: Slug
    title: str
    language: Language
    url: Annotated[str, Field(pattern=r"^https://")]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    pages: Annotated[int, Field(ge=1)]
    license: str  # why the document may be used
    notes: str = ""


class Evidence(_Strict):
    document: Slug
    page: Annotated[int, Field(ge=1)]
    # Copied from the page. Short enough to be a quotation, long enough to be unique.
    quote: Annotated[str, Field(min_length=10, max_length=300)]


QuestionType = Literal["fact", "numeric", "table", "multi_page", "unanswerable"]


class Question(_Strict):
    id: Slug
    split: Literal["dev", "test"]
    language: Language  # of the question; may differ from the document
    type: QuestionType
    question: Annotated[str, Field(min_length=5, max_length=1000)]
    answer: str | None  # None: the documents do not answer it
    answer_format: Literal["text", "number", "date", "list", "none"]
    # The parts that a right answer cannot leave out, alternatives separated by "|". See
    # correctness.py. Empty: the answer can only be judged by reading it.
    answer_keys: list[Annotated[str, Field(min_length=1, max_length=200)]] = []
    evidence: list[Evidence]
    # "draft": written by a person or a model, not checked yet. "verified": a person compared it
    # with the document.
    status: Literal["draft", "verified"]
    notes: str = ""

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        unanswerable = self.type == "unanswerable"
        if unanswerable != (self.answer is None):
            raise ValueError("exactly the unanswerable questions have no answer")
        if unanswerable != (self.answer_format == "none"):
            raise ValueError('answer_format "none" belongs to unanswerable questions')
        if unanswerable and self.answer_keys:
            raise ValueError("unanswerable questions have no answer keys")
        if self.answer and self.answer_keys:
            # A key that the expected answer itself does not have is a typo in the key.
            missing = missing_keys(self.answer_keys, self.answer, self.language)
            if missing:
                raise ValueError(f"the expected answer does not have the keys {missing}")
        if unanswerable == bool(self.evidence):
            raise ValueError("answerable questions need evidence, unanswerable ones have none")
        if self.type == "multi_page" and len({(e.document, e.page) for e in self.evidence}) < 2:
            raise ValueError("a multi_page question needs evidence on at least two pages")
        return self


class DatasetError(Exception):
    pass


class Dataset(_Strict):
    name: Slug
    version: Annotated[int, Field(ge=1)]
    description: str
    documents: list[SourceDocument]
    questions: list[Question] = []

    @model_validator(mode="after")
    def _references(self) -> Self:
        for kind, ids in [
            ("document", [document.id for document in self.documents]),
            ("question", [question.id for question in self.questions]),
        ]:
            repeated = [id_ for id_, count in Counter(ids).items() if count > 1]
            if repeated:
                raise ValueError(f"{kind} ids must be unique: {', '.join(repeated)}")
        pages = {document.id: document.pages for document in self.documents}
        for question in self.questions:
            for evidence in question.evidence:
                if evidence.document not in pages:
                    raise ValueError(f"{question.id}: unknown document {evidence.document}")
                if evidence.page > pages[evidence.document]:
                    raise ValueError(f"{question.id}: {evidence.document} has no such page")
        return self

    def document(self, id_: str) -> SourceDocument:
        return next(document for document in self.documents if document.id == id_)


def load_dataset(directory: Path) -> Dataset:
    """Reads and checks a dataset. Raises DatasetError with the file and line of a problem."""
    try:
        manifest = json.loads((directory / DOCUMENTS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DatasetError(f"{DOCUMENTS_FILE}: {exc}") from exc
    questions = []
    lines = (directory / QUESTIONS_FILE).read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            questions.append(Question.model_validate_json(line))
        except ValueError as exc:
            raise DatasetError(f"{QUESTIONS_FILE}, line {number}: {exc}") from exc
    try:
        return Dataset.model_validate({**manifest, "questions": questions})
    except ValueError as exc:
        raise DatasetError(str(exc)) from exc
