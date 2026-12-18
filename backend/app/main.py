from fastapi import FastAPI

from app.api.errors import register_error_handlers
from app.api.middleware import BodySizeLimitMiddleware
from app.api.v1 import auth, benchmark, chat, documents, health, jobs, me, models, search
from app.config import get_settings
from app.core.logging import configure_logging

# Same as pyproject.toml; a test checks it.
VERSION = "0.3.0"

# Room for the multipart wrapping around the file.
MULTIPART_OVERHEAD = 64 * 1024


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.log_format == "json")

    app = FastAPI(
        title="DocGauge API",
        description="Evidence-grounded document QA and model evaluation.",
        version=VERSION,
    )
    app.add_middleware(
        BodySizeLimitMiddleware, max_bytes=settings.max_upload_bytes + MULTIPART_OVERHEAD
    )
    register_error_handlers(app)
    for module in (health, auth, me, documents, jobs, search, models, chat, benchmark):
        app.include_router(module.router, prefix="/api/v1")
    return app


app = create_app()
