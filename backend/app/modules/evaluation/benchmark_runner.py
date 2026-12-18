"""Runs an experiment of the API in the worker, one question after the other.

Each answer is committed on its own, so a worker that stops loses at most the question it was
on, and the next slice continues with the questions that have no result. A slice ends after
SLICE_SECONDS and queues the next one: a task must end before the queue hands it out again.
Only one worker runs an experiment at a time; an advisory lock in PostgreSQL decides which.

Before each question the runner reads the experiment again: a cancelled experiment stops, and
a question whose ceiling would take the experiment over its budget is not started.
"""

import asyncio
import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.core.exceptions import DomainError
from app.db.models import (
    BenchmarkDataset,
    BenchmarkExperiment,
    BenchmarkResult,
    BenchmarkRun,
    EvaluationCase,
)
from app.modules.answering.service import AnswerService
from app.modules.documents.config import config_hash
from app.modules.evaluation import answers, cost
from app.modules.evaluation.benchmark import (
    DatasetService,
    ExperimentService,
    RunPlan,
    ceiling,
    plan_run,
    select_questions,
)
from app.modules.evaluation.dataset import Question
from app.modules.evaluation.experiment import FIXED, RunConfig, error_record

log = structlog.get_logger()

# Below the 59 minutes after which Celery stops a task, with room for one slow question.
SLICE_SECONDS = 45 * 60
STOP_AFTER_ERRORS = 3  # in a row: the model server is down, the rest would fail too

MakeService = Callable[[Session, RunPlan], AnswerService]
Digest = Callable[[Any], str | None]


@dataclass(frozen=True)
class Outcome:
    status: str  # of the experiment after the slice
    answered: int  # questions answered in this slice
    more: bool  # another slice must follow


@dataclass(frozen=True)
class _Prepared:
    runs: list[tuple[BenchmarkRun, RunPlan, list[Question]]]
    documents: dict[str, UUID]
    cases: dict[str, UUID]
    questions: dict[str, Question]
    workspace_id: UUID


class ExperimentRunner:
    def __init__(
        self,
        *,
        sessions: sessionmaker[Session],
        make_service: MakeService,
        digest: Digest = lambda _: None,
        git_sha: str | None = None,
        slice_seconds: float = SLICE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._sessions = sessions
        self._make_service = make_service
        self._digest = digest
        self._git_sha = git_sha
        self._slice_seconds = slice_seconds
        self._clock = clock

    def run(self, experiment_id: UUID) -> Outcome:
        engine = self._sessions.kw["bind"]
        assert isinstance(engine, Engine)  # noqa: S101
        # On a connection of its own: a commit does not release it, a crash does.
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock:
            key = _lock_key(experiment_id)
            if not lock.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}):
                log.info("experiment_locked", experiment_id=str(experiment_id))
                return Outcome("running", 0, more=False)
            try:
                return self._run(experiment_id)
            finally:
                lock.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})

    def _run(self, experiment_id: UUID) -> Outcome:
        started = self._clock()
        answered = 0
        with self._sessions() as session:
            experiment = session.get(BenchmarkExperiment, experiment_id)
            if experiment is None or experiment.status not in ("queued", "running"):
                return Outcome(experiment.status if experiment else "missing", 0, more=False)
            if experiment.status == "queued":
                experiment.status = "running"
                experiment.started_at = func.clock_timestamp()
                session.commit()
            try:
                prepared = self._prepare(session, experiment)
            except DomainError as exc:
                return self._finish(session, experiment_id, "failed", exc.message, answered)
            for run, plan, questions in prepared.runs:
                service = self._make_service(session, plan)
                done = set(
                    session.scalars(
                        select(EvaluationCase.case_id)
                        .join(BenchmarkResult, BenchmarkResult.case_id == EvaluationCase.id)
                        .where(BenchmarkResult.run_id == run.id)
                    )
                )
                errors_in_a_row = 0
                for question in [q for q in questions if q.id not in done]:
                    if self._clock() - started > self._slice_seconds:
                        return Outcome("running", answered, more=True)
                    session.expire_all()
                    current = session.get(BenchmarkExperiment, experiment_id)
                    assert current is not None  # noqa: S101 - RESTRICT and CASCADE keep it
                    if current.status != "running":
                        return Outcome(current.status, answered, more=False)
                    most = ceiling(plan, question)
                    budget = current.budget_usd
                    if budget is not None and current.spent_usd + most > budget:
                        reason = (
                            f"The next question could cost up to ${most}; ${current.spent_usd} "
                            f"of ${budget} is spent."
                        )
                        return self._finish(session, experiment_id, "over_budget", reason, answered)
                    record = self._answer(session, service, prepared, plan, question.id, run)
                    self._save(session, experiment_id, run, prepared, plan, record, most)
                    answered += 1
                    errors_in_a_row = errors_in_a_row + 1 if record["error"] else 0
                    if errors_in_a_row == STOP_AFTER_ERRORS:
                        reason = f"{STOP_AFTER_ERRORS} errors in a row, the last: {record['error']}"
                        return self._finish(session, experiment_id, "failed", reason, answered)
            return self._finish(session, experiment_id, "completed", None, answered)

    def _prepare(self, session: Session, experiment: BenchmarkExperiment) -> _Prepared:
        datasets = DatasetService(session)
        row = session.get(BenchmarkDataset, experiment.dataset_id)
        assert row is not None  # noqa: S101 - RESTRICT
        dataset = datasets.load(row)
        questions = select_questions(
            dataset, experiment.questions.get("split"), experiment.questions.get("limit")
        )
        documents = ExperimentService(session).documents(experiment.workspace_id, dataset)
        settings = get_settings()
        runs = []
        for run in session.scalars(
            select(BenchmarkRun)
            .where(BenchmarkRun.experiment_id == experiment.id)
            .order_by(BenchmarkRun.position)
        ):
            plan = plan_run(
                RunConfig.model_validate(run.settings),
                settings.llm_models,
                reranker=bool(settings.reranker_model),
            )
            meta = {
                "dataset": {
                    "name": row.name,
                    "version": row.version,
                    "questions_sha256": row.questions_sha256,
                },
                "settings": plan.settings.fingerprint(),
                "model": {
                    "model": plan.model.model,
                    "digest": self._digest(plan.model),
                    "context_tokens": plan.model.context_tokens,
                },
                "prompt_sha256": plan.prompt.sha256,
                "config_hash": config_hash(),
                "embedding_model": settings.embedding_model,
                "reranker_model": (
                    settings.reranker_model
                    if plan.settings.rerank and plan.settings.searches
                    else None
                ),
            }
            run.meta = _start(run.meta, meta, self._git_sha, run.key)
            runs.append((run, plan, questions))
        session.commit()
        cases = dict(
            session.execute(
                select(EvaluationCase.case_id, EvaluationCase.id).where(
                    EvaluationCase.dataset_id == row.id
                )
            ).all()
        )
        return _Prepared(
            runs=runs,
            documents=documents,
            cases=cases,
            questions={q.id: q for q in dataset.questions},
            workspace_id=experiment.workspace_id,
        )

    def _answer(
        self,
        session: Session,
        service: AnswerService,
        prepared: _Prepared,
        plan: RunPlan,
        question_id: str,
        run: BenchmarkRun,
    ) -> dict[str, Any]:
        question = prepared.questions[question_id]
        started = time.perf_counter()
        try:
            result = asyncio.run(
                answers.answer_question(
                    service,
                    prepared.workspace_id,
                    question,
                    prepared.documents,
                    plan.settings.repair,
                    plan.settings.context,
                )
            )
            return answers.record(result, answers.Scorer(prepared.documents))
        except Exception as exc:  # every failure is a result, see experiment.py
            session.rollback()
            log.warning(
                "experiment_question_failed",
                run=run.key,
                question=question.id,
                error_type=type(exc).__name__,
            )
            return error_record(question.id, question.type, exc, time.perf_counter() - started)

    def _save(
        self,
        session: Session,
        experiment_id: UUID,
        run: BenchmarkRun,
        prepared: _Prepared,
        plan: RunPlan,
        record: dict[str, Any],
        most: Decimal,
    ) -> None:
        input_tokens = record.get("input_tokens")
        output_tokens = record.get("output_tokens")
        # Nothing found: the model was not asked, so nothing was spent.
        asked = record["error"] is not None or record.get("output") is not None
        usd = cost.spent(plan.model, input_tokens, output_tokens, most) if asked else Decimal(0)
        session.add(
            BenchmarkResult(
                run_id=run.id,
                case_id=prepared.cases[record["id"]],
                record=record,
                error=record["error"],
                seconds=record["seconds"],
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=usd,
            )
        )
        if usd:
            session.execute(
                update(BenchmarkRun)
                .where(BenchmarkRun.id == run.id)
                .values(spent_usd=BenchmarkRun.spent_usd + usd)
            )
            session.execute(
                update(BenchmarkExperiment)
                .where(BenchmarkExperiment.id == experiment_id)
                .values(spent_usd=BenchmarkExperiment.spent_usd + usd)
            )
        session.commit()

    def _finish(
        self,
        session: Session,
        experiment_id: UUID,
        status: str,
        error: str | None,
        answered: int,
    ) -> Outcome:
        session.rollback()
        # Only a running experiment: a cancel that came in meanwhile stays.
        session.execute(
            update(BenchmarkExperiment)
            .where(BenchmarkExperiment.id == experiment_id, BenchmarkExperiment.status == "running")
            .values(status=status, error=error, finished_at=func.clock_timestamp())
        )
        session.commit()
        log.info("experiment_finished", experiment_id=str(experiment_id), status=status)
        return Outcome(status, answered, more=False)


class SettingChangedError(DomainError):
    code = "setting_changed"


def _start(
    saved: dict[str, Any] | None, meta: dict[str, Any], git_sha: str | None, key: str
) -> dict[str, Any]:
    """The run's meta: written at its start, then only checked. See RunStore.start."""
    if saved is not None:
        changed = [field for field in FIXED if saved.get(field) != meta.get(field)]
        if changed:
            raise SettingChangedError(
                f"{key}: {', '.join(changed)} changed since the run started. The answers would "
                "mix two settings; start a new experiment."
            )
        result = dict(saved)
    else:
        result = dict(meta)
    commits = list(result.get("git_shas", []))
    if git_sha and git_sha not in commits:
        commits.append(git_sha)
    result["git_shas"] = commits
    return result


def _lock_key(experiment_id: UUID) -> int:
    """A signed 64-bit number for pg_try_advisory_lock."""
    digest = hashlib.sha256(b"experiment:" + experiment_id.bytes).digest()
    return int.from_bytes(digest[:8], "big", signed=True)
