from datetime import timedelta
from uuid import UUID

from app.config import get_settings
from app.db.session import get_session_factory
from app.modules.documents.config import pipeline_config
from app.modules.documents.parsers.docling import DoclingParser
from app.modules.documents.parsers.ocr import TesseractOcr
from app.modules.documents.parsers.pdfium import PdfiumParser
from app.modules.documents.processor import DocumentProcessor, sweep
from app.modules.providers.inference import InferenceClient, InferenceEmbedder
from app.storage import get_storage
from app.workers.celery_app import PROCESS_TASK, SWEEP_TASK, celery_app
from app.workers.dispatch import dispatch_job


@celery_app.task(name=PROCESS_TASK)
def process_document(job_id: str) -> None:
    settings = get_settings()
    parser_class = DoclingParser if settings.parser == "docling" else PdfiumParser
    DocumentProcessor(
        sessions=get_session_factory(),
        storage=get_storage(),
        parser=parser_class(max_pages=settings.max_pdf_pages, ocr=TesseractOcr()),
        embedder=InferenceEmbedder(
            InferenceClient(url=settings.inference_url), model=settings.embedding_model
        ),
        config=pipeline_config(),
        lease=timedelta(seconds=settings.job_lease_seconds),
        max_attempts=settings.job_max_attempts,
    ).process(UUID(job_id))


@celery_app.task(name=SWEEP_TASK)
def sweep_jobs() -> None:
    sweep(
        sessions=get_session_factory(),
        dispatch=dispatch_job,
        max_attempts=get_settings().job_max_attempts,
    )
