"""The backend with ``GET /metrics`` around it, for the application dashboard (FR-48, NFR-18).

docker-compose.yml starts this in place of ``app.main``. The backend is not changed and knows
nothing of it. Only the standard library is used: the image has the packages of the backend.

The names and labels are those of the AI service (tacticlens_ai/observability/metrics.py), so
one query works for both; Prometheus tells them apart by the job. No label holds an address as
it was asked for: it can name a match or a report, and the one of an invitation is a secret.
``/metrics`` itself lies outside ``/api/``, so the web client's proxy does not pass it on.
"""

from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, MutableMapping
from importlib import import_module
from math import inf
from time import monotonic
from typing import Any

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Any]]
Send = Callable[[Any], Awaitable[None]]
App = Callable[[Scope, Receive, Send], Awaitable[None]]

METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
# What the description of the backend leaves out.
REFUSED_OR_FAILED = ("401", "403", "404", "409", "410", "413", "500", "502", "503")
# NFR-04 is about 1 second.
BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, inf)
_REQUESTS = "tacticlens_http_requests_total"
_SECONDS = "tacticlens_http_request_duration_seconds"


class Monitored:
    """An ASGI application that counts what the one inside answers.

    ``paths`` are those of its OpenAPI description. Prometheus sees no increase in a series that
    starts with 1, so every answer that a route is known to give starts with 0.
    """

    def __init__(self, app: App, paths: Mapping[str, Mapping[str, Any]]) -> None:
        self._app = app
        self._requests: defaultdict[tuple[str, str, int], int] = defaultdict(int)
        self._buckets: defaultdict[tuple[str, str], list[int]] = defaultdict(
            lambda: [0] * len(BUCKETS)
        )
        self._sums: defaultdict[tuple[str, str], float] = defaultdict(float)
        for route, methods in paths.items():
            for method, operation in methods.items():
                # "4XX" and "default" are allowed there too.
                for status in filter(str.isdigit, (*operation["responses"], *REFUSED_OR_FAILED)):
                    self._requests[route, method.upper(), int(status)] = 0
                self._buckets[route, method.upper()] = [0] * len(BUCKETS)
        self._requests["unmatched", "GET", 404] = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        if scope["path"] == "/metrics":
            await self._page(send)
            return
        started = monotonic()
        answered: float | None = None
        status = 500  # what the client gets when the backend breaks before it answers

        async def note(message: Any) -> None:
            nonlocal answered, status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                answered = monotonic()  # an e-mail that is sent after the answer does not count

        try:
            await self._app(scope, receive, note)
        finally:
            # The router leaves the route that it found in the scope.
            route = getattr(scope.get("route"), "path", None) or "unmatched"
            method = scope["method"] if scope["method"] in METHODS else "other"
            self._count(route, method, status, (answered or monotonic()) - started)

    def _count(self, route: str, method: str, status: int, seconds: float) -> None:
        self._requests[route, method, status] += 1
        self._sums[route, method] += seconds
        buckets = self._buckets[route, method]
        for index, most in enumerate(BUCKETS):
            buckets[index] += seconds <= most

    async def _page(self, send: Send) -> None:
        headers = [(b"content-type", b"text/plain; version=0.0.4; charset=utf-8")]
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": self.render().encode()})

    def render(self) -> str:
        """The text format of Prometheus. A route is a text of the code, with nothing to escape."""
        lines = [
            f"# HELP {_REQUESTS} HTTP requests that were answered",
            f"# TYPE {_REQUESTS} counter",
        ]
        for (route, method, status), count in self._requests.items():
            labels = f'route="{route}",method="{method}",status="{status}"'
            lines.append(f"{_REQUESTS}{{{labels}}} {count}")
        lines += [
            f"# HELP {_SECONDS} Time to answer an HTTP request",
            f"# TYPE {_SECONDS} histogram",
        ]
        for (route, method), buckets in self._buckets.items():
            labels = f'route="{route}",method="{method}"'
            for most, count in zip(BUCKETS, buckets, strict=True):
                le = "+Inf" if most == inf else most
                lines.append(f'{_SECONDS}_bucket{{{labels},le="{le}"}} {count}')
            lines.append(f"{_SECONDS}_sum{{{labels}}} {self._sums[route, method]}")
            lines.append(f"{_SECONDS}_count{{{labels}}} {buckets[-1]}")
        return "\n".join(lines) + "\n"


def create_app() -> Monitored:
    app = import_module("app.main").create_app()
    return Monitored(app, app.openapi()["paths"])
