"""Every error leaves the API as RFC 9457 application/problem+json."""

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.core import exceptions as errors

log = structlog.get_logger()

STATUS_BY_ERROR: dict[type[errors.DomainError], int] = {
    errors.InvalidCredentialsError: 401,
    errors.TooManyLoginsError: 429,
    errors.DocumentNotFoundError: 404,
    errors.JobNotFoundError: 404,
    errors.NothingToProcessError: 409,
    errors.FileTooLargeError: 413,
    errors.NotAPdfError: 415,
    errors.InvalidCursorError: 400,
    errors.UploadConflictError: 409,
    errors.SearchUnavailableError: 503,
    errors.RerankingDisabledError: 400,
    errors.ModelNotFoundError: 404,
    errors.ModelUnavailableError: 503,
    errors.ConversationNotFoundError: 404,
    errors.ModelCannotSeeError: 400,
    errors.DatasetNotFoundError: 404,
    errors.DatasetExistsError: 409,
    errors.DatasetPublishedError: 409,
    errors.DatasetNotPublishedError: 409,
    errors.InvalidDatasetError: 422,
    errors.ExperimentNotFoundError: 404,
    errors.RunNotFoundError: 404,
    errors.InvalidExperimentError: 422,
    errors.DocumentsMissingError: 409,
    errors.BudgetRequiredError: 422,
    errors.ExperimentFinishedError: 409,
}


def problem(
    status: int,
    detail: str,
    *,
    code: str | None = None,
    headers: Mapping[str, str] | None = None,
    **extra: Any,
) -> JSONResponse:
    title = HTTPStatus(status).phrase
    return JSONResponse(
        {
            "type": "about:blank",
            "title": title,
            "status": status,
            "code": code or title.lower().replace(" ", "_"),
            "detail": detail,
            **extra,
        },
        status_code=status,
        headers=headers,
        media_type="application/problem+json",
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(errors.DomainError)
    def _domain(_: Request, exc: errors.DomainError) -> JSONResponse:
        headers = (
            {"Retry-After": str(exc.retry_after)}
            if isinstance(exc, errors.TooManyLoginsError)
            else None
        )
        status = STATUS_BY_ERROR.get(type(exc), 400)
        return problem(status, exc.message, code=exc.code, headers=headers)

    @app.exception_handler(HTTPException)
    def _http(_: Request, exc: HTTPException) -> JSONResponse:
        return problem(exc.status_code, str(exc.detail), headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Only where and why. The rejected input itself is not echoed back.
        details = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        return problem(422, "The request is not valid.", code="validation_error", errors=details)

    @app.exception_handler(Exception)
    def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled_error", path=request.url.path, exc_info=exc)
        return problem(500, "Something went wrong on our side.")
