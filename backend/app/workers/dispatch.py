from uuid import UUID

from app.workers.celery_app import PROCESS_TASK, celery_app


def dispatch_job(job_id: UUID) -> None:
    """Raises if the broker cannot be reached."""
    celery_app.send_task(PROCESS_TASK, args=[str(job_id)], retry=False)
