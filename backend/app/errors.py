"""Errors in the format of the web client: code, message and, for one wrong input, field."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

log = logging.getLogger("tacticlens")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, field: str | None = None, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.field = status, code, message, field
        self.extra = extra  # more keys for the body


def unauthorized() -> ApiError:
    return ApiError(401, "invalid_token", "Sign in to continue.")


def forbidden(message: str = "Your role does not include this action.") -> ApiError:
    return ApiError(403, "forbidden", message)


def _body(
    status: int, code: str, message: str, field: str | None = None, extra: dict | None = None
) -> JSONResponse:
    content = {"code": code, "message": message, **(extra or {})}
    if field:
        content["field"] = field
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse(content, status, headers)


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(_: Request, e: ApiError):
        return _body(e.status, e.code, e.message, e.field, e.extra)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(_: Request, e: RequestValidationError):
        # The message of pydantic is not passed on: it can repeat the input, a password included.
        names = [part for part in e.errors()[0]["loc"][1:] if isinstance(part, str)]
        field = names[-1] if names else None
        message = f"The value of {field} is not valid." if field else "The request is not valid."
        return _body(422, "invalid_input", message, field)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, e: HTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "request_failed")
        return _body(e.status_code, code, str(e.detail))

    @app.exception_handler(Exception)
    async def unexpected(_: Request, e: Exception):
        log.error("unexpected error", exc_info=e)
        return _body(500, "internal_error", "Something went wrong. Please try again.")
