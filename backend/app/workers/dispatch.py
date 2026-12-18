from uuid import UUID

from app.workers.celery_app import (
    EXPERIMENT_TASK,
    EXPERIMENTS_QUEUE,
    PROCESS_TASK,
    celery_app,
)


def dispatch_job(job_id: UUID) -> None:
    """Raises if the broker cannot be reached."""
    celery_app.send_task(PROCESS_TASK, args=[str(job_id)], retry=False)


def dispatch_experiment(experiment_id: UUID) -> None:
    """Raises if the broker cannot be reached."""
    celery_app.send_task(
        EXPERIMENT_TASK, args=[str(experiment_id)], queue=EXPERIMENTS_QUEUE, retry=False
    )
