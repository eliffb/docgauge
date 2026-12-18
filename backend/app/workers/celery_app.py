from typing import Any

from celery import Celery
from celery.signals import setup_logging

from app.config import get_settings
from app.core.logging import configure_logging

DOCUMENTS_QUEUE = "documents"
PROCESS_TASK = "documents.process"
SWEEP_TASK = "documents.sweep"
SWEEP_INTERVAL_SECONDS = 30
# Their own queue, so that a long experiment never holds up the processing of uploads.
EXPERIMENTS_QUEUE = "experiments"
EXPERIMENT_TASK = "experiments.run"
EXPERIMENT_SWEEP_TASK = "experiments.sweep"
EXPERIMENT_SWEEP_INTERVAL_SECONDS = 5 * 60

celery_app = Celery(
    "docgauge",
    broker=str(get_settings().redis_url),
    include=["app.workers.document_tasks", "app.workers.experiment_tasks"],
)
celery_app.conf.update(
    task_default_queue=DOCUMENTS_QUEUE,
    task_ignore_result=True,  # results live in PostgreSQL
    task_acks_late=True,
    worker_prefetch_multiplier=1,  # do not hoard messages that another worker could take
    # OCR of a dense page takes about 2 s, so 500 scanned pages need at least 15 minutes.
    task_soft_time_limit=59 * 60,
    task_time_limit=60 * 60,
    broker_connection_retry_on_startup=True,
    broker_transport_options={
        # Must be longer than the time limit, or Redis hands a running task out again.
        "visibility_timeout": 90 * 60,
        # Publishing from the API must fail quickly when Redis is down.
        "socket_connect_timeout": 2,
        "max_retries": 1,
    },
    beat_schedule={
        "sweep": {
            "task": SWEEP_TASK,
            "schedule": SWEEP_INTERVAL_SECONDS,
            "options": {"expires": SWEEP_INTERVAL_SECONDS},
        },
        "sweep-experiments": {
            "task": EXPERIMENT_SWEEP_TASK,
            "schedule": EXPERIMENT_SWEEP_INTERVAL_SECONDS,
            "options": {"expires": EXPERIMENT_SWEEP_INTERVAL_SECONDS},
        },
    },
)


@setup_logging.connect
def _configure_logging(**_: Any) -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.log_format == "json")
