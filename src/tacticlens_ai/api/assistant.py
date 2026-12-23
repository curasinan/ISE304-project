"""``POST /assistant/ask``: one question about one match of the caller's team.

The route reads its body itself instead of declaring it as a parameter. Two
things follow from that: the token is checked before a single byte of the body
is read (HTTP 401 whatever the body is), and a body above the size limit is
refused without being read to its end.
"""

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.requests import ClientDisconnect

from tacticlens_ai.api.deps import require_auth
from tacticlens_ai.api.errors import ErrorBody
from tacticlens_ai.assistant.schemas import AskRequest, AssistantAnswer
from tacticlens_ai.assistant.service import AssistantService
from tacticlens_ai.auth import AuthContext

router = APIRouter(tags=["assistant"])

_ERRORS: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorBody, "description": "The Content-Length header is not a number."},
    401: {"model": ErrorBody, "description": "No valid bearer token."},
    402: {"model": ErrorBody, "description": "The monthly AI quota of the team is used up."},
    403: {
        "model": ErrorBody,
        "description": "Not a coach or analyst of the team, or the match is not in its library.",
    },
    413: {"model": ErrorBody, "description": "The request body or the question is too long."},
    415: {"model": ErrorBody, "description": "The body is not sent as application/json."},
    422: {"model": ErrorBody, "description": "The body does not fit the schema."},
    502: {
        "model": ErrorBody,
        "description": "The model gave no answer that its tool results support, or the "
        "model provider rejected the request.",
    },
    503: {
        "model": ErrorBody,
        "description": "No model answered, or the match statistics are not available.",
    },
}


def _invalid(message: str, *where: str, kind: str = "value_error") -> RequestValidationError:
    return RequestValidationError([{"loc": ("body", *where), "msg": message, "type": kind}])


def _is_json(content_type: str | None) -> bool:
    media_type = (content_type or "").partition(";")[0].strip().lower()
    return media_type == "application/json" or (
        media_type.startswith("application/") and media_type.endswith("+json")
    )


async def _read_body(request: Request, limit: int) -> bytes:
    """The request body, or HTTP 413 as soon as it is known to be above ``limit`` bytes."""
    too_large = HTTPException(413, f"The request body is larger than {limit} bytes.")
    declared = request.headers.get("content-length")
    if declared is not None:
        if not declared.isascii() or not declared.isdigit():
            raise HTTPException(400, "The Content-Length header is not a number.")
        if int(declared) > limit:
            raise too_large
    body = bytearray()
    try:
        async for chunk in request.stream():
            body += chunk
            if len(body) > limit:
                raise too_large
    except ClientDisconnect:
        # Nobody reads this response; it keeps the log free of an error that is none.
        raise HTTPException(400, "The request body is incomplete.") from None
    return bytes(body)


def _not_a_json_number(constant: str) -> None:
    raise ValueError(constant)


def _parse(body: bytes) -> AskRequest:
    try:
        data = json.loads(body.decode("utf-8"), parse_constant=_not_a_json_number)
    except (ValueError, RecursionError):
        raise _invalid("The body is not valid JSON.", kind="json_invalid") from None
    if not isinstance(data, dict):
        raise _invalid("The body has to be a JSON object.", kind="dict_type")
    try:
        return AskRequest.model_validate(data)
    except ValidationError as error:
        # Where the problem is and what kind it is; never the value that was sent.
        raise RequestValidationError(
            [
                {"loc": ("body", *problem["loc"]), "msg": problem["msg"], "type": problem["type"]}
                for problem in error.errors(include_input=False, include_url=False)
            ]
        ) from None


@router.post(
    "/assistant/ask",
    response_model=AssistantAnswer,
    responses=_ERRORS,
    summary="Ask the analyst assistant one question about one match",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": AskRequest.model_json_schema()}},
        }
    },
)
async def ask(
    request: Request, ctx: Annotated[AuthContext, Depends(require_auth)]
) -> AssistantAnswer:
    """Answer a question from the statistics of the match, and from nothing else.

    The answer lists the statistics and tools it is based on. ``status`` is
    ``answered``, ``no_data`` (the statistics that the question needs do not
    exist) or ``refused`` (the question cannot be answered from match statistics).
    """
    service: AssistantService = request.app.state.assistant
    if not _is_json(request.headers.get("content-type")):
        raise HTTPException(415, "Send the body as application/json.")
    asked = _parse(await _read_body(request, service.config.max_body_bytes))
    return await service.ask(
        question=asked.question, match_id=asked.match_id, team_id=asked.team_id, ctx=ctx
    )
