"""One error envelope for every HTTP error: ``{"error": {"code": ..., "message": ...}}``."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from tacticlens_ai.auth import InvalidCredentials
from tacticlens_ai.gateway.errors import (
    AllModelsFailed,
    GatewayError,
    InputTooLarge,
    ProviderRejected,
    QuotaExceeded,
    UnknownModel,
)

logger = logging.getLogger("tacticlens_ai.api")

_GATEWAY_STATUS: dict[type[GatewayError], int] = {
    QuotaExceeded: 402,
    InputTooLarge: 413,
    UnknownModel: 422,
    ProviderRejected: 502,
    AllModelsFailed: 503,
}
_HTTP_CODES = {401: "invalid_credentials", 403: "forbidden", 404: "not_found", 405: "not_allowed"}


def error_response(
    status: int, code: str, message: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(
        status_code=status, content={"error": {"code": code, "message": message}}, headers=headers
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(InvalidCredentials)
    async def invalid_credentials(request: Request, error: InvalidCredentials) -> JSONResponse:
        return error_response(
            401,
            "invalid_credentials",
            "A valid bearer token is required.",
            {"WWW-Authenticate": "Bearer"},
        )

    @app.exception_handler(GatewayError)
    async def gateway_error(request: Request, error: GatewayError) -> JSONResponse:
        if isinstance(error, AllModelsFailed):
            logger.error("all models failed: %s", error.failures)
        return error_response(_GATEWAY_STATUS.get(type(error), 500), error.code, str(error))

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
