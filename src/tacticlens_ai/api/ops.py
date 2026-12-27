"""``GET /health``, ``GET /metrics`` and the count of every HTTP request.

Neither endpoint asks for a token, and neither calls a model. ``/metrics`` is for
Prometheus inside the deployment: a reverse proxy must not publish it (docs/deploy.md).
"""

import asyncio
import logging
import time
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from tacticlens_ai import __version__
from tacticlens_ai.auth import BackendAuthProvider
from tacticlens_ai.gateway import Gateway, MonthBudget
from tacticlens_ai.observability import Monitoring
from tacticlens_ai.observability.events import Observer, RequestFinished

logger = logging.getLogger("tacticlens_ai.api")

router = APIRouter(tags=["operations"])

CHECK_SECONDS = 2.0  # how long the usage store may take to answer a check
_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})


class HealthReport(BaseModel):
    status: Literal["ok", "unavailable"]
    version: str
    checks: dict[str, Literal["ok", "failed"]]
    login: Literal["backend", "development"]
    tracing: Literal["on", "off"]


async def _month_budget(request: Request) -> MonthBudget | None:
    """The spend of the month, or None when the usage store cannot be read and written."""
    gateway: Gateway = request.app.state.gateway
    try:
        async with asyncio.timeout(CHECK_SECONDS):
            return await gateway.month_budget()
    except Exception as error:
        logger.error("the usage store does not work (%s)", type(error).__name__)
        return None


@router.get(
    "/health",
    response_model=HealthReport,
    responses={503: {"model": HealthReport, "description": "No question can be answered."}},
    summary="Whether the service can work",
)
async def health(request: Request, response: Response) -> HealthReport:
    """HTTP 200 when the usage store can be read and written, else HTTP 503.

    Every question holds a part of the quota before it asks a model. Without the usage
    store, or with one on a full disk, every question would fail. The
    model providers are not asked: a check must not cost money, and when Claude does not
    answer, the local model does. Failures of a provider are in the metrics. ``login`` says
    who checks a token; it does not say that the backend can be reached.
    """
    monitoring: Monitoring = request.app.state.monitoring
    provider = request.app.state.auth_provider
    works = await _month_budget(request) is not None
    response.status_code = 200 if works else 503
    return HealthReport(
        status="ok" if works else "unavailable",
        version=__version__,
        checks={"usage_store": "ok" if works else "failed"},
        login="backend" if isinstance(provider, BackendAuthProvider) else "development",
        tracing="off" if monitoring.tracing is None else "on",
    )


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    monitoring: Monitoring = request.app.state.monitoring
    monitoring.metrics.show_month(await _month_budget(request))
    page, content_type = monitoring.metrics.render(request.headers.get("accept", ""))
    return Response(page, headers={"Content-Type": content_type})


class CountRequests:
    """ASGI middleware that reports every HTTP request with its route, status and time."""

    def __init__(self, app: ASGIApp, observer: Observer) -> None:
        self._app = app
        self._observer = observer

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started = time.monotonic()
        status = 500  # what the client gets when the service breaks before it answers

        async def note_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self._app(scope, receive, note_status)
        finally:
            # The router leaves the route it found in the scope. A path without one is not
            # repeated: every address that a stranger tries would be a series of its own.
            route = getattr(scope.get("route"), "path", None) or "unmatched"
            method = scope["method"] if scope["method"] in _METHODS else "other"
            self._observer.request_finished(
                RequestFinished(
                    route=route,
                    method=method,
                    status=status,
                    seconds=time.monotonic() - started,
                )
            )
