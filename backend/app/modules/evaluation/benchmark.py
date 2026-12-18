"""Datasets and experiments through the API: import, publish, plan with a cost estimate, cancel.

The worker runs what is planned here, see benchmark_runner.py. The rules are those of the
command line (dataset.py, experiment.py): a published dataset never changes, a run continues
only with the same setting, and errors count as wrong answers.
"""

import hashlib
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import (
    BudgetRequiredError,
    DatasetExistsError,
    DatasetNotFoundError,
    DatasetNotPublishedError,
    DatasetPublishedError,
    DocumentsMissingError,
    ExperimentFinishedError,
    ExperimentNotFoundError,
    InvalidDatasetError,
    InvalidExperimentError,
)
from app.db.models import (
    BenchmarkDataset,
    BenchmarkExperiment,
    BenchmarkRun,
    Document,
    EvaluationCase,
    WorkspaceMember,
)
from app.modules.answering.prompts import CURRENT, Prompt, load_prompt
from app.modules.answering.service import PAGES_PROMPT
from app.modules.evaluation import cost
from app.modules.evaluation.dataset import Dataset, Question, SourceDocument
from app.modules.evaluation.experiment import RunConfig
from app.modules.providers.llm.config import ModelConfig

# Enough to find the problems, short enough to read.
MAX_REPORTED_PROBLEMS = 10
FINISHED = ("completed", "failed", "cancelled", "over_budget")
Split = Literal["dev", "test"]


def questions_sha256(questions: Sequence[Question]) -> str:
    """Of the questions as canonical JSON lines: the same questions give the same hash, however
    they were written in the file."""
    text = "".join(question.model_dump_json() + "\n" for question in questions)
    return hashlib.sha256(text.encode()).hexdigest()


class DatasetService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, dataset_id: UUID, *, user_id: UUID) -> BenchmarkDataset:
        """Only from the caller's workspaces; any other is "not found", never "forbidden"."""
        dataset = self._session.scalar(
            select(BenchmarkDataset)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == BenchmarkDataset.workspace_id)
            .where(BenchmarkDataset.id == dataset_id, WorkspaceMember.user_id == user_id)
        )
        if dataset is None:
            raise DatasetNotFoundError
        return dataset

    def in_workspace(self, workspace_id: UUID) -> list[BenchmarkDataset]:
        return list(
            self._session.scalars(
                select(BenchmarkDataset)
                .where(BenchmarkDataset.workspace_id == workspace_id)
                .order_by(BenchmarkDataset.created_at.desc(), BenchmarkDataset.id)
            )
        )

    def create(
        self,
        *,
        workspace_id: UUID,
        user_id: UUID,
        name: str,
        version: int,
        description: str,
        documents: list[SourceDocument],
    ) -> BenchmarkDataset:
        try:
            # Checks the documents on their own: unique ids.
            Dataset(name=name, version=version, description=description, documents=documents)
        except ValidationError as exc:
            raise InvalidDatasetError(_problems(exc)) from exc
        dataset = BenchmarkDataset(
            workspace_id=workspace_id,
            name=name,
            version=version,
            description=description,
            documents=[document.model_dump() for document in documents],
            created_by=user_id,
        )
        try:
            with self._session.begin_nested():
                self._session.add(dataset)
                self._session.flush()
        except IntegrityError as exc:
            raise DatasetExistsError from exc
        self._session.refresh(dataset)
        return dataset

    def cases(self, dataset: BenchmarkDataset) -> list[EvaluationCase]:
        return list(
            self._session.scalars(
                select(EvaluationCase)
                .where(EvaluationCase.dataset_id == dataset.id)
                .order_by(EvaluationCase.position)
            )
        )

    def load(self, dataset: BenchmarkDataset) -> Dataset:
        """The dataset in the format of the command line, checked as a whole."""
        questions = [Question.model_validate(case.data) for case in self.cases(dataset)]
        return Dataset.model_validate(
            {
                "name": dataset.name,
                "version": dataset.version,
                "description": dataset.description,
                "documents": dataset.documents,
                "questions": questions,
            }
        )

    def import_cases(self, dataset: BenchmarkDataset, jsonl: str) -> tuple[int, int]:
        """Adds the questions of a questions.jsonl file, all or none. A question with the id of
        one already there replaces it. Returns (added, replaced)."""
        if dataset.status == "published":
            raise DatasetPublishedError
        problems: list[str] = []
        new: list[Question] = []
        for number, line in enumerate(jsonl.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                new.append(Question.model_validate_json(line))
            except ValidationError as exc:
                problems.append(f"line {number}: {_problems(exc)}")
        repeated = sorted({q.id for q in new if sum(o.id == q.id for o in new) > 1})
        if repeated:
            problems.append(f"repeated in the file: {', '.join(repeated)}")
        if problems:
            raise InvalidDatasetError(_join(problems))
        if not new:
            raise InvalidDatasetError("The file has no questions.")

        existing = {case.case_id: case for case in self.cases(dataset)}
        merged = {case_id: Question.model_validate(c.data) for case_id, c in existing.items()}
        merged.update({question.id: question for question in new})
        try:
            # Evidence must point to a document of the dataset and to one of its pages.
            Dataset.model_validate(
                {
                    "name": dataset.name,
                    "version": dataset.version,
                    "description": dataset.description,
                    "documents": dataset.documents,
                    "questions": list(merged.values()),
                }
            )
        except ValidationError as exc:
            raise InvalidDatasetError(_problems(exc)) from exc

        position = max((case.position for case in existing.values()), default=0)
        replaced = 0
        for question in new:
            data = question.model_dump(mode="json")
            case = existing.get(question.id)
            if case is not None:
                case.data, case.split, case.type = data, question.split, question.type
                replaced += 1
                continue
            position += 1
            self._session.add(
                EvaluationCase(
                    dataset_id=dataset.id,
                    case_id=question.id,
                    position=position,
                    split=question.split,
                    type=question.type,
                    data=data,
                )
            )
        self._session.flush()
        return len(new) - replaced, replaced

    def publish(self, dataset: BenchmarkDataset) -> BenchmarkDataset:
        if dataset.status == "published":
            raise DatasetPublishedError
        try:
            loaded = self.load(dataset)
        except ValidationError as exc:
            raise InvalidDatasetError(_problems(exc)) from exc
        if not loaded.questions:
            raise InvalidDatasetError("A dataset without questions cannot be published.")
        dataset.status = "published"
        dataset.questions_sha256 = questions_sha256(loaded.questions)
        dataset.published_at = datetime.now(UTC)
        self._session.flush()
        return dataset

    def question_count(self, dataset: BenchmarkDataset) -> int:
        return (
            self._session.scalar(
                select(func.count()).where(EvaluationCase.dataset_id == dataset.id)
            )
            or 0
        )


class ExperimentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: UUID
    name: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")]
    description: Annotated[str, Field(max_length=2000)] = ""
    # Settings are tuned on dev; test is for the final experiments. None: both.
    split: Split | None = None
    limit: Annotated[int, Field(ge=1)] | None = None
    runs: Annotated[list[RunConfig], Field(min_length=1, max_length=20)]
    # Required as soon as a paid model is in the runs. The worker never starts a question
    # whose ceiling would take the experiment over it.
    budget_usd: Annotated[Decimal, Field(ge=0, le=100_000, decimal_places=4)] | None = None


@dataclass(frozen=True)
class RunPlan:
    key: str
    settings: RunConfig
    model: ModelConfig
    prompt: Prompt
    estimated_usd: Decimal


@dataclass(frozen=True)
class Plan:
    dataset: Dataset
    questions: list[Question]
    documents: dict[str, UUID]  # dataset document id -> uploaded document
    runs: list[RunPlan]

    @property
    def estimated_usd(self) -> Decimal:
        return sum((run.estimated_usd for run in self.runs), Decimal(0))


def select_questions(dataset: Dataset, split: str | None, limit: int | None) -> list[Question]:
    questions = [q for q in dataset.questions if split is None or q.split == split]
    return questions[:limit] if limit else questions


def ceiling(run: RunPlan, question: Question) -> Decimal:
    """The most that one question of the run can cost."""
    sources, source_chars = run.settings.sources, cost.SOURCE_CHARS
    if run.settings.context == "closed_book":
        sources = 0
    elif run.settings.context == "oracle" and question.evidence:
        # The pages of the evidence, whole.
        sources = len({(e.document, e.page) for e in question.evidence})
        source_chars = cost.PAGE_CHARS
    tokens = cost.ceiling_tokens(
        run.model,
        run.prompt,
        question.question,
        sources=sources,
        pages=run.settings.pages,
        repair=run.settings.repair,
        source_chars=source_chars,
    )
    return cost.price(run.model, tokens)


def plan_run(settings: RunConfig, models: Sequence[ModelConfig], *, reranker: bool) -> RunPlan:
    """Checks that the setting can run here. Estimates nothing yet."""
    model = next((m for m in models if m.id == settings.model), None)
    if model is None:
        raise InvalidExperimentError(f"No model {settings.model!r} on this server.")
    if settings.pages and not model.vision:
        raise InvalidExperimentError(f"{model.id} cannot read images, so pages is not possible.")
    if settings.rerank and settings.searches and not reranker:
        raise InvalidExperimentError("This server has no reranker: set rerank to false.")
    if model.api_key_env and not os.environ.get(model.api_key_env):
        raise InvalidExperimentError(f"{model.id}: the server has no API key for it.")
    try:
        cost.check_price(model)
    except cost.UnknownPriceError as exc:
        raise InvalidExperimentError(f"{exc}; set them in DOCGAUGE_LLM_MODELS.") from exc
    try:
        prompt = load_prompt(settings.prompt_version(CURRENT, PAGES_PROMPT))
    except FileNotFoundError as exc:
        raise InvalidExperimentError(f"No prompt {settings.prompt!r}.") from exc
    return RunPlan(settings.key(prompt.version), settings, model, prompt, Decimal(0))


class ExperimentService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._datasets = DatasetService(session)

    def plan(self, request: ExperimentRequest, *, workspace_id: UUID) -> Plan:
        """Everything that can be checked before the first question, with the cost estimate."""
        row = self._session.get(BenchmarkDataset, request.dataset_id)
        if row is None or row.workspace_id != workspace_id:
            raise DatasetNotFoundError
        if row.status != "published":
            raise DatasetNotPublishedError
        dataset = self._datasets.load(row)
        questions = select_questions(dataset, request.split, request.limit)
        if not questions:
            raise InvalidExperimentError("No questions of the dataset are in this split.")
        settings = get_settings()
        runs = []
        for setting in request.runs:
            run = plan_run(setting, settings.llm_models, reranker=bool(settings.reranker_model))
            estimate = sum((ceiling(run, question) for question in questions), Decimal(0))
            runs.append(RunPlan(run.key, run.settings, run.model, run.prompt, estimate))
        keys = [run.key for run in runs]
        if len(set(keys)) < len(keys):
            raise InvalidExperimentError("Two runs have the same setting.")
        plan = Plan(dataset, questions, self.documents(workspace_id, dataset), runs)
        if plan.estimated_usd > 0 and request.budget_usd is None:
            raise BudgetRequiredError
        return plan

    def documents(self, workspace_id: UUID, dataset: Dataset) -> dict[str, UUID]:
        """The uploaded document of each dataset document, found by its SHA-256."""
        wanted = {document.sha256: document.id for document in dataset.documents}
        found = self._session.execute(
            select(Document.checksum, Document.id).where(
                Document.workspace_id == workspace_id,
                Document.checksum.in_(wanted),
                Document.status == "ready",
            )
        ).all()
        documents = {wanted[checksum]: document_id for checksum, document_id in found}
        missing = sorted(set(wanted.values()) - documents.keys())
        if missing:
            raise DocumentsMissingError(
                f"Not uploaded and ready in this workspace: {', '.join(missing)}. "
                "Upload the PDFs of the dataset first."
            )
        return documents

    def create(
        self, request: ExperimentRequest, plan: Plan, *, workspace_id: UUID, user_id: UUID
    ) -> BenchmarkExperiment:
        experiment = BenchmarkExperiment(
            workspace_id=workspace_id,
            dataset_id=request.dataset_id,
            name=request.name,
            description=request.description,
            questions={"split": request.split, "limit": request.limit},
            budget_usd=request.budget_usd,
            estimated_usd=plan.estimated_usd,
            created_by=user_id,
        )
        self._session.add(experiment)
        self._session.flush()
        for position, run in enumerate(plan.runs, start=1):
            self._session.add(
                BenchmarkRun(
                    experiment_id=experiment.id,
                    position=position,
                    key=run.key,
                    settings=run.settings.model_dump(),
                    estimated_usd=run.estimated_usd,
                )
            )
        self._session.flush()
        self._session.refresh(experiment)
        return experiment

    def get(self, experiment_id: UUID, *, user_id: UUID) -> BenchmarkExperiment:
        experiment = self._session.scalar(
            select(BenchmarkExperiment)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == BenchmarkExperiment.workspace_id)
            .where(BenchmarkExperiment.id == experiment_id, WorkspaceMember.user_id == user_id)
        )
        if experiment is None:
            raise ExperimentNotFoundError
        return experiment

    def in_workspace(self, workspace_id: UUID, *, limit: int) -> list[BenchmarkExperiment]:
        """Newest first."""
        return list(
            self._session.scalars(
                select(BenchmarkExperiment)
                .where(BenchmarkExperiment.workspace_id == workspace_id)
                .order_by(BenchmarkExperiment.created_at.desc(), BenchmarkExperiment.id)
                .limit(limit)
            )
        )

    def runs(self, experiment: BenchmarkExperiment) -> list[BenchmarkRun]:
        return list(
            self._session.scalars(
                select(BenchmarkRun)
                .where(BenchmarkRun.experiment_id == experiment.id)
                .order_by(BenchmarkRun.position)
            )
        )

    def cancel(self, experiment: BenchmarkExperiment) -> BenchmarkExperiment:
        """The worker stops before its next question; the answers so far are kept."""
        changed = self._session.execute(
            update(BenchmarkExperiment)
            .where(
                BenchmarkExperiment.id == experiment.id,
                BenchmarkExperiment.status.in_(("queued", "running")),
            )
            .values(status="cancelled", finished_at=func.clock_timestamp())
        ).rowcount  # type: ignore[attr-defined]
        if not changed:
            raise ExperimentFinishedError
        self._session.refresh(experiment)
        return experiment


def _problems(exc: ValidationError) -> str:
    problems = [
        ".".join(str(part) for part in error["loc"]) + f": {error['msg']}"
        if error["loc"]
        else error["msg"]
        for error in exc.errors()
    ]
    return _join(problems)


def _join(problems: list[str]) -> str:
    shown = problems[:MAX_REPORTED_PROBLEMS]
    more = len(problems) - len(shown)
    return "; ".join(shown) + (f"; and {more} more" if more else "")
