from collections.abc import Callable
from functools import lru_cache
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from redis import Redis
from sqlalchemy import text

from app.config import get_settings
from app.db.session import get_engine

router = APIRouter(prefix="/health", tags=["health"])
log = structlog.get_logger()

Check = Callable[[], None]
CheckStatus = Literal["ok", "unavailable"]


class LiveResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ReadyResponse(BaseModel):
    status: CheckStatus
    checks: dict[str, CheckStatus]


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(str(get_settings().redis_url), socket_connect_timeout=3, socket_timeout=3)


def check_database() -> None:
    with get_engine().connect() as connection:
        connection.execute(text("SELECT 1"))


def check_redis() -> None:
    get_redis().ping()


def get_checks() -> dict[str, Check]:
    return {"database": check_database, "redis": check_redis}


@router.get("/live")
def live() -> LiveResponse:
    """The process is up. Does not touch any dependency."""
    return LiveResponse()


@router.get("/ready", responses={503: {"model": ReadyResponse}})
def ready(
    response: Response, checks: Annotated[dict[str, Check], Depends(get_checks)]
) -> ReadyResponse:
    """The process can serve requests: PostgreSQL and Redis are reachable."""
    results: dict[str, CheckStatus] = {}
    for name, check in checks.items():
        try:
            check()
            results[name] = "ok"
        except Exception as exc:
            # Connection errors can contain hosts and user names, so only the type is logged.
            log.warning("readiness_check_failed", check=name, error_type=type(exc).__name__)
            results[name] = "unavailable"

    healthy = all(result == "ok" for result in results.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyResponse(status="ok" if healthy else "unavailable", checks=results)
