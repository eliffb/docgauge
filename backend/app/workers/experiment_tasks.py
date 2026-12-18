import os
from datetime import timedelta
from uuid import UUID

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import BenchmarkExperiment, BenchmarkResult, BenchmarkRun
from app.db.repositories.documents import DocumentRepository
from app.db.session import get_session_factory
from app.modules.answering.pages import PageImages
from app.modules.answering.service import AnswerService
from app.modules.documents.config import config_hash
from app.modules.evaluation.benchmark import RunPlan
from app.modules.evaluation.benchmark_runner import SLICE_SECONDS, ExperimentRunner
from app.modules.evaluation.experiment import model_digest
from app.modules.providers.inference import InferenceClient, InferenceEmbedder, InferenceReranker
from app.modules.providers.llm.config import build_provider
from app.modules.retrieval.service import RetrievalService
from app.storage import get_storage
from app.workers.celery_app import EXPERIMENT_SWEEP_TASK, EXPERIMENT_TASK, celery_app
from app.workers.dispatch import dispatch_experiment

log = structlog.get_logger()


def answer_service(session: Session, plan: RunPlan) -> AnswerService:
    settings = get_settings()
    client = InferenceClient(url=settings.inference_url)
    documents = DocumentRepository(session)
    return AnswerService(
        retrieval=RetrievalService(
            session=session,
            embedder=InferenceEmbedder(client, model=settings.embedding_model),
            reranker=(
                InferenceReranker(client, model=settings.reranker_model)
                if plan.settings.rerank and plan.settings.searches
                else None
            ),
            config_hash=config_hash(),
        ),
        documents=documents,
        provider=build_provider(plan.model),
        model=plan.model,
        prompt=plan.prompt,
        pages=PageImages(storage=get_storage(), documents=documents)
        if plan.settings.pages
        else None,
        sources=plan.settings.sources,
        rerank=plan.settings.rerank and plan.settings.searches,
    )


@celery_app.task(name=EXPERIMENT_TASK)
def run_experiment(experiment_id: str) -> None:
    outcome = ExperimentRunner(
        sessions=get_session_factory(),
        make_service=answer_service,
        digest=model_digest,
        git_sha=os.environ.get("GIT_SHA") or None,
    ).run(UUID(experiment_id))
    if outcome.more:
        dispatch_experiment(UUID(experiment_id))


# A slice that has written nothing for this long has lost its worker.
STALLED_AFTER = timedelta(seconds=SLICE_SECONDS) + timedelta(minutes=15)
QUEUED_AFTER = timedelta(minutes=5)  # a dispatch that did not reach the queue


@celery_app.task(name=EXPERIMENT_SWEEP_TASK)
def sweep_experiments() -> None:
    """Queues again experiments that wait too long or whose worker stopped. Two workers on
    one experiment are no risk: the advisory lock lets only one of them run it."""
    with get_session_factory()() as session:
        last_result = (
            select(func.max(BenchmarkResult.created_at))
            .join(BenchmarkRun, BenchmarkRun.id == BenchmarkResult.run_id)
            .where(BenchmarkRun.experiment_id == BenchmarkExperiment.id)
            .scalar_subquery()
        )
        last_sign = func.coalesce(last_result, BenchmarkExperiment.started_at)
        now = func.clock_timestamp()
        ids = session.scalars(
            select(BenchmarkExperiment.id).where(
                (
                    (BenchmarkExperiment.status == "queued")
                    & (BenchmarkExperiment.created_at < now - QUEUED_AFTER)
                )
                | ((BenchmarkExperiment.status == "running") & (last_sign < now - STALLED_AFTER))
            )
        ).all()
    for experiment_id in ids:
        log.info("experiment_redispatched", experiment_id=str(experiment_id))
        dispatch_experiment(experiment_id)
