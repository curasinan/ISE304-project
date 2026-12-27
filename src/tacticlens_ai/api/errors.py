"""One format for every HTTP error: ``{"code": ..., "message": ...}``.

The web client reads the same two fields from every service (frontend/src/api/client.ts).
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from tacticlens_ai.assistant.errors import AssistantError
from tacticlens_ai.auth import AuthUnavailable, InvalidCredentials
from tacticlens_ai.gateway.errors import (
    AllModelsFailed,
    GatewayError,
    InputTooLarge,
    ProviderRejected,
    QuotaExceeded,
    UnknownModel,
)
from tacticlens_ai.tools.base import MetricsUnavailable

logger = logging.getLogger("tacticlens_ai.api")

_GATEWAY_STATUS: dict[type[GatewayError], int] = {
    QuotaExceeded: 402,
    InputTooLarge: 413,
    UnknownModel: 422,
    ProviderRejected: 502,
    AllModelsFailed: 503,
}
_HTTP_CODES = {
    400: "bad_request",
    401: "invalid_credentials",
    403: "forbidden",
    404: "not_found",
    405: "not_allowed",
    413: "request_too_large",
    415: "unsupported_media_type",
}


class ErrorBody(BaseModel):
    """The body of every error reply of this service."""

    code: str  # stable; clients decide by this
    message: str  # for people; may change


def error_response(
    status: int, code: str, message: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    content = {"code": code, "message": message}
    return JSONResponse(status_code=status, content=content, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(InvalidCredentials)
    async def invalid_credentials(request: Request, error: InvalidCredentials) -> JSONResponse:
        return error_response(
            401,
            "invalid_credentials",
            "A valid bearer token is required.",
            {"WWW-Authenticate": "Bearer"},
        )

    @app.exception_handler(AuthUnavailable)
    async def auth_unavailable(request: Request, error: AuthUnavailable) -> JSONResponse:
        # Not 401: the web client ends the session of the user then.
        return error_response(
            503,
            "auth_unavailable",
            "Your login cannot be checked at the moment. Please try again later.",
        )

    @app.exception_handler(GatewayError)
    async def gateway_error(request: Request, error: GatewayError) -> JSONResponse:
        if isinstance(error, AllModelsFailed):
            logger.error("all models failed: %s", error.failures)
        return error_response(_GATEWAY_STATUS.get(type(error), 500), error.code, str(error))

    @app.exception_handler(AssistantError)
    async def assistant_error(request: Request, error: AssistantError) -> JSONResponse:
        return error_response(error.status, error.code, str(error))

    @app.exception_handler(MetricsUnavailable)
    async def metrics_unavailable(request: Request, error: MetricsUnavailable) -> JSONResponse:
        # Which operation failed is in the log; the client needs to know only that it can retry.
        return error_response(
            503,
            error.code,
            "The match statistics are not available at the moment. Please try again later.",
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        # Where the problem is and what kind it is; never the value that was sent.
        problems = "; ".join(
            f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}"
            for problem in error.errors()
        )
        return error_response(422, "invalid_request", problems)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(error.status_code, "http_error")
        return error_response(error.status_code, code, str(error.detail), error.headers)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, error: Exception) -> JSONResponse:
        # The details go to the log. The client learns nothing about the inside of the service.
        logger.exception("unhandled error on %s %s", request.method, request.url.path)
        return error_response(500, "internal_error", "The request could not be processed.")
