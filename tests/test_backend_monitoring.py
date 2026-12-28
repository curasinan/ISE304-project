"""ops/backend/monitored.py: the numbers of the backend for Prometheus (FR-48, NFR-18).

The backend is stood in for by a small application: these tests do not depend on its files.
"""

import re
import sys
from types import ModuleType

import httpx
import pytest
from fastapi import BackgroundTasks, FastAPI, Response
from starlette.types import Receive, Scope, Send

import monitored
from tacticlens_ai.observability.events import RequestFinished
from tacticlens_ai.observability.metrics import ServiceMetrics


def backend() -> FastAPI:
    app = FastAPI(openapi_url="/api/openapi.json")

    @app.get("/api/matches/{match_id}/metrics")
    def metrics(match_id: str) -> dict[str, str]:
        return {"match": match_id}

    @app.post("/api/invitations/{token}/accept", status_code=204, response_class=Response)
    def accept(token: str) -> None: ...

    @app.delete("/api/reports/{report_id}")
    def delete(report_id: str) -> None:
        raise RuntimeError("the database is gone")

    return app


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> monitored.Monitored:
    package, main = ModuleType("app"), ModuleType("app.main")
    main.create_app = backend  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "app", package)
    monkeypatch.setitem(sys.modules, "app.main", main)
    return monitored.create_app()


async def ask(app: monitored.Monitored, method: str, path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend") as client:
        return await client.request(method, path)


async def samples(app: monitored.Monitored) -> dict[str, float]:
    """The lines of the page: the series with its labels, and the value."""
    page = (await ask(app, "GET", "/metrics")).text
    lines = [line for line in page.splitlines() if not line.startswith("#")]
    return {name: float(value) for name, _, value in (line.rpartition(" ") for line in lines)}


def requests(route: str, method: str, status: int) -> str:
    labels = f'route="{route}",method="{method}",status="{status}"'
    return f"tacticlens_http_requests_total{{{labels}}}"


METRICS = "/api/matches/{match_id}/metrics"


async def test_the_backend_answers_as_before(app: monitored.Monitored) -> None:
    answer = await ask(app, "GET", "/api/matches/m-1/metrics")
    assert (answer.status_code, answer.json()) == (200, {"match": "m-1"})
    assert (await ask(app, "GET", "/api/nothing")).status_code == 404


async def test_every_request_is_counted_with_its_route_and_status(app: monitored.Monitored) -> None:
    for match in ("m-1", "m-2"):
        await ask(app, "GET", f"/api/matches/{match}/metrics")

    page = await samples(app)

    assert page[requests(METRICS, "GET", 200)] == 2
    count = "tacticlens_http_request_duration_seconds_count"
    assert page[f'{count}{{route="{METRICS}",method="GET"}}'] == 2


async def test_no_address_that_somebody_asked_for_is_on_the_page(app: monitored.Monitored) -> None:
    # The token of an invitation is a login for whoever reads it, and every made-up address
    # would be a series of its own.
    await ask(app, "POST", "/api/invitations/secret-token/accept")
    await ask(app, "GET", "/api/made-up")
    await ask(app, "BREW", "/api/made-up")

    text = (await ask(app, "GET", "/metrics")).text

    assert "secret-token" not in text
    assert "made-up" not in text
    assert "BREW" not in text
    page = await samples(app)
    assert page[requests("/api/invitations/{token}/accept", "POST", 204)] == 1
    assert page[requests("unmatched", "GET", 404)] == 1
    assert page[requests("unmatched", "other", 404)] == 1


async def test_a_request_that_breaks_is_an_error(app: monitored.Monitored) -> None:
    assert (await ask(app, "DELETE", "/api/reports/r-1")).status_code == 500
    page = await samples(app)
    assert page[requests("/api/reports/{report_id}", "DELETE", 500)] == 1


async def test_a_backend_that_breaks_without_an_answer_is_an_error_too() -> None:
    async def broken(scope: Scope, receive: Receive, send: Send) -> None:
        raise RuntimeError("nothing was sent")

    app = monitored.Monitored(broken, paths={})
    with pytest.raises(RuntimeError):
        await app({"type": "http", "method": "GET", "path": "/api/x"}, None, None)

    assert (await samples(app))[requests("unmatched", "GET", 500)] == 1


async def test_the_first_request_of_a_route_is_an_increase(app: monitored.Monitored) -> None:
    # Prometheus sees no increase in a series that starts with 1, and in a demo many an address
    # is asked for once.
    page = await samples(app)
    for status in (200, 401, 403, 404, 409, 410, 413, 422, 500, 502, 503):
        assert page[requests(METRICS, "GET", status)] == 0
    assert page[requests("unmatched", "GET", 404)] == 0
    assert page[requests("/api/invitations/{token}/accept", "POST", 204)] == 0
    labels = f'route="{METRICS}",method="GET"'
    assert page[f'tacticlens_http_request_duration_seconds_bucket{{{labels},le="0.5"}}'] == 0
    assert page[f"tacticlens_http_request_duration_seconds_count{{{labels}}}"] == 0


async def test_a_description_without_a_number_does_not_stop_the_backend() -> None:
    app = FastAPI()
    app.get("/api/x", responses={"4XX": {"description": "refused"}, "default": {}})(lambda: None)
    paths = app.openapi()["paths"]
    assert {"4XX", "default"} <= set(paths["/api/x"]["get"]["responses"])
    page = await samples(monitored.Monitored(app, paths))
    assert page[requests("/api/x", "GET", 200)] == 0


async def test_the_time_ends_with_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    # The backend sends an e-mail after the answer, and a mail server may take 20 seconds.
    now = 100.0
    app = FastAPI()

    def send_mail() -> None:
        nonlocal now
        now += 20

    @app.post("/api/x")
    def answer(later: BackgroundTasks) -> None:
        nonlocal now
        now += 0.25
        later.add_task(send_mail)

    monkeypatch.setattr(monitored, "monotonic", lambda: now)
    wrapped = monitored.Monitored(app, app.openapi()["paths"])
    assert (await ask(wrapped, "POST", "/api/x")).status_code == 200
    assert now == 120.25
    labels = 'route="/api/x",method="POST"'
    page = await samples(wrapped)
    assert page[f"tacticlens_http_request_duration_seconds_sum{{{labels}}}"] == 0.25


async def test_the_time_is_counted_in_buckets_that_grow(
    app: monitored.Monitored, monkeypatch: pytest.MonkeyPatch
) -> None:
    times = iter([10.0, 10.3, 20.0, 21.5])
    monkeypatch.setattr(monitored, "monotonic", lambda: next(times))
    for _ in range(2):
        await ask(app, "GET", "/api/matches/m-1/metrics")

    page = await samples(app)

    name = "tacticlens_http_request_duration_seconds"
    labels = f'route="{METRICS}",method="GET"'
    buckets = {
        le: page[f'{name}_bucket{{{labels},le="{le}"}}'] for le in ("0.25", "0.5", "1.0", "+Inf")
    }
    assert buckets == {"0.25": 0, "0.5": 1, "1.0": 1, "+Inf": 2}  # NFR-04 is about 1 second
    assert page[f"{name}_sum{{{labels}}}"] == pytest.approx(1.8)
    assert page[f"{name}_count{{{labels}}}"] == 2  # MatchMetricsSlow asks for it


async def test_the_page_is_in_the_format_that_prometheus_reads(app: monitored.Monitored) -> None:
    await ask(app, "GET", "/api/matches/m-1/metrics")
    answer = await ask(app, "GET", "/metrics")
    # Prometheus 3 refuses a page without a content type that it knows.
    assert answer.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"
    assert answer.text.endswith("\n")
    kinds = dict(re.findall(r"^# TYPE (\S+) (\S+)$", answer.text, re.MULTILINE))
    assert kinds == {
        "tacticlens_http_requests_total": "counter",
        "tacticlens_http_request_duration_seconds": "histogram",
    }


async def test_reading_the_page_is_no_request_to_the_application(app: monitored.Monitored) -> None:
    for _ in range(3):
        await ask(app, "GET", "/metrics")
    assert "/metrics" not in {
        route for name in await samples(app) for route in re.findall(r'route="([^"]*)"', name)
    }


async def test_the_names_and_labels_are_those_of_the_ai_service(app: monitored.Monitored) -> None:
    # One query then works for both, and Prometheus tells them apart by the job.
    service = ServiceMetrics(())
    service.request_finished(RequestFinished("/assistant/ask", "POST", 200, 1.0))
    text = service.render("text/plain")[0].decode()

    def shape(page: str) -> set[tuple[str, frozenset[str]]]:
        series = re.findall(r"^(tacticlens_http_\w+)\{(.*)\} ", page, re.MULTILINE)
        return {(name, frozenset(re.findall(r'(\w+)="', labels))) for name, labels in series}

    await ask(app, "GET", "/api/matches/m-1/metrics")
    assert shape((await ask(app, "GET", "/metrics")).text) == shape(text)


async def test_the_start_of_the_backend_goes_through(app: monitored.Monitored) -> None:
    seen: list[str] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        seen.append(scope["type"])

    await monitored.Monitored(inner, paths={})({"type": "lifespan"}, None, None)
    assert seen == ["lifespan"]
