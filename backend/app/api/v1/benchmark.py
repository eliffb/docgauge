"""Datasets and experiments. An experiment is planned and checked here, and run by the worker."""

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

import structlog
from fastapi import APIRouter, Body, Depends, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select

from app.api.deps import CurrentMembership, CurrentUser, DbSession
from app.api.pagination import decode_cursor, encode_cursor
from app.core.exceptions import RunNotFoundError
from app.db.models import (
    BenchmarkDataset,
    BenchmarkExperiment,
    BenchmarkResult,
    BenchmarkRun,
    EvaluationCase,
)
from app.modules.evaluation.benchmark import (
    DatasetService,
    ExperimentRequest,
    ExperimentService,
    Plan,
    select_questions,
)
from app.modules.evaluation.dataset import Dataset, Slug, SourceDocument
from app.modules.evaluation.experiment import RunConfig
from app.modules.evaluation.reports import (
    METRICS,
    Scored,
    Share,
    compare,
    score_report,
    share,
    values,
)
from app.workers.dispatch import dispatch_experiment

router = APIRouter(tags=["benchmark"])
log = structlog.get_logger()

DatasetStatus = Literal["draft", "published"]
ExperimentStatus = Literal["queued", "running", "completed", "failed", "cancelled", "over_budget"]
DispatchExperiment = Callable[[UUID], None]


def get_experiment_dispatch() -> DispatchExperiment:
    return dispatch_experiment


class DatasetCreate(BaseModel):
    name: Slug
    version: Annotated[int, Field(ge=1)] = 1
    description: Annotated[str, Field(max_length=2000)] = ""
    documents: Annotated[list[SourceDocument], Field(min_length=1, max_length=200)]


class DatasetOut(BaseModel):
    id: UUID
    workspace_id: UUID
    name: str
    version: int
    description: str
    status: DatasetStatus
    documents: list[SourceDocument]
    questions: int
    # Of the questions as canonical JSON lines; set when the dataset is published.
    questions_sha256: str | None
    created_at: datetime
    published_at: datetime | None


class DatasetList(BaseModel):
    items: list[DatasetOut]


class ImportResult(BaseModel):
    added: int
    replaced: int
    questions: int  # in the dataset after the import


def _dataset_out(service: DatasetService, dataset: BenchmarkDataset) -> DatasetOut:
    return DatasetOut(
        id=dataset.id,
        workspace_id=dataset.workspace_id,
        name=dataset.name,
        version=dataset.version,
        description=dataset.description,
        status=dataset.status,  # type: ignore[arg-type]
        documents=[SourceDocument.model_validate(d) for d in dataset.documents],
        questions=service.question_count(dataset),
        questions_sha256=dataset.questions_sha256,
        created_at=dataset.created_at,
        published_at=dataset.published_at,
    )


@router.post("/workspaces/{workspace_id}/datasets", status_code=status.HTTP_201_CREATED)
def create_dataset(
    body: DatasetCreate, membership: CurrentMembership, user: CurrentUser, db: DbSession
) -> DatasetOut:
    """A draft: add questions with cases:import, then publish it."""
    service = DatasetService(db)
    dataset = service.create(
        workspace_id=membership.workspace_id,
        user_id=user.id,
        name=body.name,
        version=body.version,
        description=body.description,
        documents=body.documents,
    )
    db.commit()
    return _dataset_out(service, dataset)


@router.get("/workspaces/{workspace_id}/datasets")
def list_datasets(membership: CurrentMembership, db: DbSession) -> DatasetList:
    service = DatasetService(db)
    return DatasetList(
        items=[_dataset_out(service, d) for d in service.in_workspace(membership.workspace_id)]
    )


@router.get("/datasets/{dataset_id}")
def get_dataset(dataset_id: UUID, user: CurrentUser, db: DbSession) -> DatasetOut:
    service = DatasetService(db)
    return _dataset_out(service, service.get(dataset_id, user_id=user.id))


@router.post("/datasets/{dataset_id}/cases:import")
def import_cases(
    dataset_id: UUID,
    user: CurrentUser,
    db: DbSession,
    body: Annotated[
        str,
        Body(
            media_type="application/x-ndjson",
            description="questions.jsonl: one question per line, as in datasets/README.md.",
        ),
    ],
) -> ImportResult:
    """All lines or none. A question with the id of one already there replaces it."""
    service = DatasetService(db)
    dataset = service.get(dataset_id, user_id=user.id)
    added, replaced = service.import_cases(dataset, body)
    db.commit()
    return ImportResult(added=added, replaced=replaced, questions=service.question_count(dataset))


@router.post("/datasets/{dataset_id}/publish")
def publish_dataset(dataset_id: UUID, user: CurrentUser, db: DbSession) -> DatasetOut:
    """Checks the whole dataset and freezes it. A change after this is a new version."""
    service = DatasetService(db)
    dataset = service.publish(service.get(dataset_id, user_id=user.id))
    db.commit()
    return _dataset_out(service, dataset)


class ExperimentCreate(ExperimentRequest):
    # Only the estimate: nothing is saved and no model is asked.
    dry_run: bool = False


class RunEstimate(BaseModel):
    key: str
    model: str
    hosted: bool
    estimated_usd: Decimal


class Estimate(BaseModel):
    """The most the experiment can cost: every source as long as possible, every answer as long
    as the model may write. The real cost is usually much lower."""

    questions: int
    runs: list[RunEstimate]
    estimated_usd: Decimal
    budget_usd: Decimal | None
    within_budget: bool


class ShareOut(BaseModel):
    value: float
    low: float  # 95% bootstrap interval
    high: float
    questions: int


class RunOut(BaseModel):
    key: str
    settings: RunConfig
    meta: dict[str, Any] | None
    done: int
    errors: int
    estimated_usd: Decimal
    spent_usd: Decimal
    supported: ShareOut | None
    correct: ShareOut | None
    grounded: ShareOut | None
    abstained: ShareOut | None


class ExperimentOut(BaseModel):
    id: UUID
    workspace_id: UUID
    dataset_id: UUID
    name: str
    description: str
    status: ExperimentStatus
    error: str | None
    questions: int
    budget_usd: Decimal | None
    estimated_usd: Decimal
    # What counts against the budget: the provider's token counts, or the ceiling of a question
    # where it gave none (an error, a time-out).
    spent_usd: Decimal
    runs: list[RunOut]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


def _estimate(plan: Plan, budget: Decimal | None) -> Estimate:
    return Estimate(
        questions=len(plan.questions),
        runs=[
            RunEstimate(
                key=run.key,
                model=run.model.id,
                hosted=run.model.is_hosted,
                estimated_usd=run.estimated_usd,
            )
            for run in plan.runs
        ],
        estimated_usd=plan.estimated_usd,
        budget_usd=budget,
        within_budget=budget is None or plan.estimated_usd <= budget,
    )


def _share_out(value: Share | None) -> ShareOut | None:
    return ShareOut(**value.__dict__) if value else None


def _dataset_of(db: DbSession, experiment: BenchmarkExperiment) -> Dataset:
    dataset_row = db.get(BenchmarkDataset, experiment.dataset_id)
    assert dataset_row is not None  # noqa: S101 - RESTRICT
    return DatasetService(db).load(dataset_row)


def _records(db: DbSession, run: BenchmarkRun) -> list[dict[str, Any]]:
    return list(db.scalars(select(BenchmarkResult.record).where(BenchmarkResult.run_id == run.id)))


def _experiment_out(db: DbSession, experiment: BenchmarkExperiment) -> ExperimentOut:
    service = ExperimentService(db)
    dataset = _dataset_of(db, experiment)
    total = len(
        select_questions(
            dataset, experiment.questions.get("split"), experiment.questions.get("limit")
        )
    )
    runs = []
    for run in service.runs(experiment):
        records = _records(db, run)
        scored = score_report({"questions": records}, dataset)
        runs.append(
            RunOut(
                key=run.key,
                settings=RunConfig.model_validate(run.settings),
                meta=run.meta,
                done=len(records),
                errors=sum(1 for record in records if record.get("error")),
                estimated_usd=run.estimated_usd,
                spent_usd=run.spent_usd,
                **{
                    metric: _share_out(share(values(scored, metric)))
                    for metric in ("supported", "correct", "grounded", "abstained")
                },
            )
        )
    return ExperimentOut(
        id=experiment.id,
        workspace_id=experiment.workspace_id,
        dataset_id=experiment.dataset_id,
        name=experiment.name,
        description=experiment.description,
        status=experiment.status,  # type: ignore[arg-type]
        error=experiment.error,
        questions=total,
        budget_usd=experiment.budget_usd,
        estimated_usd=experiment.estimated_usd,
        spent_usd=experiment.spent_usd,
        runs=runs,
        created_at=experiment.created_at,
        started_at=experiment.started_at,
        finished_at=experiment.finished_at,
    )


@router.post(
    "/workspaces/{workspace_id}/experiments",
    status_code=status.HTTP_201_CREATED,
    responses={200: {"model": Estimate, "description": "dry_run: the estimate only"}},
)
def create_experiment(
    body: ExperimentCreate,
    membership: CurrentMembership,
    user: CurrentUser,
    db: DbSession,
    response: Response,
    dispatch: Annotated[DispatchExperiment, Depends(get_experiment_dispatch)],
) -> ExperimentOut | Estimate:
    """Checks every setting and estimates the cost before anything runs. With dry_run, only
    the estimate is returned."""
    service = ExperimentService(db)
    request = ExperimentRequest.model_validate(body.model_dump(exclude={"dry_run"}))
    plan = service.plan(request, workspace_id=membership.workspace_id)
    if body.dry_run:
        response.status_code = status.HTTP_200_OK
        return _estimate(plan, body.budget_usd)
    experiment = service.create(
        request, plan, workspace_id=membership.workspace_id, user_id=user.id
    )
    db.commit()
    try:
        dispatch(experiment.id)
    except Exception as exc:
        log.warning(
            "experiment_dispatch_failed",
            experiment_id=str(experiment.id),
            error_type=type(exc).__name__,
        )
    return _experiment_out(db, experiment)


class ExperimentSummary(BaseModel):
    id: UUID
    dataset_id: UUID
    dataset: str  # name and version, for example "bench v1"
    name: str
    status: ExperimentStatus
    runs: list[str]  # their keys
    budget_usd: Decimal | None
    spent_usd: Decimal
    created_at: datetime
    finished_at: datetime | None


class ExperimentList(BaseModel):
    items: list[ExperimentSummary]


@router.get("/workspaces/{workspace_id}/experiments")
def list_experiments(
    membership: CurrentMembership,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ExperimentList:
    """Newest first, without scores: open an experiment for those."""
    service = ExperimentService(db)
    experiments = service.in_workspace(membership.workspace_id, limit=limit)
    names = {
        row.id: f"{row.name} v{row.version}"
        for row in db.scalars(
            select(BenchmarkDataset).where(
                BenchmarkDataset.id.in_({e.dataset_id for e in experiments})
            )
        )
    }
    return ExperimentList(
        items=[
            ExperimentSummary(
                id=e.id,
                dataset_id=e.dataset_id,
                dataset=names[e.dataset_id],
                name=e.name,
                status=e.status,  # type: ignore[arg-type]
                runs=[run.key for run in service.runs(e)],
                budget_usd=e.budget_usd,
                spent_usd=e.spent_usd,
                created_at=e.created_at,
                finished_at=e.finished_at,
            )
            for e in experiments
        ]
    )


class DifferenceOut(BaseModel):
    """second minus first over the questions both runs answered, with a paired bootstrap."""

    metric: str
    first: ShareOut
    second: ShareOut
    mean: float
    low: float
    high: float
    questions: int
    better: int  # questions where the second run is better
    worse: int
    decided: bool  # the 95% interval does not contain zero


class Outcome(BaseModel):
    correct: bool | None
    grounded: bool | None
    supported: bool | None
    abstained: bool | None
    error: bool
    text: str


class QuestionDiff(BaseModel):
    question_id: str
    question: str
    type: str
    language: str
    answer: str | None  # the expected answer; None for an unanswerable question
    first: Outcome
    second: Outcome


class ComparisonOut(BaseModel):
    first: str
    second: str
    metrics: list[DifferenceOut]
    questions: list[QuestionDiff]  # in the dataset's order


def _outcome(scored: Scored) -> Outcome:
    return Outcome(
        correct=scored.correct,
        grounded=scored.grounded,
        supported=scored.supported,
        abstained=scored.abstained,
        error=scored.error,
        text=scored.text,
    )


@router.get("/experiments/{experiment_id}/compare")
def compare_runs(
    experiment_id: UUID,
    user: CurrentUser,
    db: DbSession,
    first: Annotated[str, Query(max_length=200, description="The key of the baseline run.")],
    second: Annotated[str, Query(max_length=200, description="The key of the run to compare.")],
) -> ComparisonOut:
    """Is the second run better than the first, more than chance, and on which questions?"""
    service = ExperimentService(db)
    experiment = service.get(experiment_id, user_id=user.id)
    runs = {run.key: run for run in service.runs(experiment)}
    if first not in runs or second not in runs:
        raise RunNotFoundError
    dataset = _dataset_of(db, experiment)
    a = score_report({"questions": _records(db, runs[first])}, dataset)
    b = score_report({"questions": _records(db, runs[second])}, dataset)
    metrics = []
    for metric in METRICS:
        result = compare(a, b, metric)
        if result is None:
            continue
        d = result.difference
        metrics.append(
            DifferenceOut(
                metric=metric,
                first=ShareOut(**result.first.__dict__),
                second=ShareOut(**result.second.__dict__),
                mean=d.mean,
                low=d.low,
                high=d.high,
                questions=d.questions,
                better=d.better,
                worse=d.worse,
                decided=d.decided,
            )
        )
    by_id_a = {s.question_id: s for s in a}
    by_id_b = {s.question_id: s for s in b}
    return ComparisonOut(
        first=first,
        second=second,
        metrics=metrics,
        questions=[
            QuestionDiff(
                question_id=q.id,
                question=q.question,
                type=q.type,
                language=q.language,
                answer=q.answer,
                first=_outcome(by_id_a[q.id]),
                second=_outcome(by_id_b[q.id]),
            )
            for q in dataset.questions
            if q.id in by_id_a and q.id in by_id_b
        ],
    )


@router.get("/experiments/{experiment_id}")
def get_experiment(experiment_id: UUID, user: CurrentUser, db: DbSession) -> ExperimentOut:
    """Progress, cost and the scores so far, with their 95% intervals."""
    experiment = ExperimentService(db).get(experiment_id, user_id=user.id)
    return _experiment_out(db, experiment)


@router.post("/experiments/{experiment_id}/cancel")
def cancel_experiment(experiment_id: UUID, user: CurrentUser, db: DbSession) -> ExperimentOut:
    """The worker stops before its next question. The answers so far stay."""
    service = ExperimentService(db)
    experiment = service.cancel(service.get(experiment_id, user_id=user.id))
    db.commit()
    return _experiment_out(db, experiment)


class ResultOut(BaseModel):
    id: UUID
    run: str
    question_id: str
    error: str | None
    seconds: float
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: Decimal
    # The answer as the model wrote it, with its scores; as a line of the command line's files.
    record: dict[str, Any]
    created_at: datetime


class ResultPage(BaseModel):
    items: list[ResultOut]
    next_cursor: str | None


@router.get("/experiments/{experiment_id}/results")
def list_results(
    experiment_id: UUID,
    user: CurrentUser,
    db: DbSession,
    run: Annotated[str | None, Query(max_length=200, description="Only this run's key.")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> ResultPage:
    """Oldest first, so that a page does not change while the experiment runs."""
    experiment = ExperimentService(db).get(experiment_id, user_id=user.id)
    query = (
        select(BenchmarkResult, BenchmarkRun.key, EvaluationCase.case_id)
        .join(BenchmarkRun, BenchmarkRun.id == BenchmarkResult.run_id)
        .join(EvaluationCase, EvaluationCase.id == BenchmarkResult.case_id)
        .where(BenchmarkRun.experiment_id == experiment.id)
    )
    if run is not None:
        query = query.where(BenchmarkRun.key == run)
    if cursor is not None:
        created_at, result_id = decode_cursor(cursor)
        query = query.where(
            or_(
                BenchmarkResult.created_at > created_at,
                and_(BenchmarkResult.created_at == created_at, BenchmarkResult.id > result_id),
            )
        )
    rows = db.execute(
        query.order_by(BenchmarkResult.created_at, BenchmarkResult.id).limit(limit + 1)
    ).all()
    items = [
        ResultOut(
            id=result.id,
            run=key,
            question_id=case_id,
            error=result.error,
            seconds=result.seconds,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cost_usd=result.cost_usd,
            record=result.record,
            created_at=result.created_at,
        )
        for result, key, case_id in rows[:limit]
    ]
    last = items[-1] if len(rows) > limit else None
    return ResultPage(
        items=items, next_cursor=encode_cursor(last.created_at, last.id) if last else None
    )
