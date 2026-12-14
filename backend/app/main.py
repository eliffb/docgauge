from fastapi import FastAPI

from app.api.v1 import health, me
from app.config import get_settings
from app.core.logging import configure_logging


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.environment == "production")

    app = FastAPI(
        title="DocGauge API",
        description="Evidence-grounded document QA and model evaluation.",
        version="0.1.0",
    )
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(me.router, prefix="/api/v1")
    return app


app = create_app()
