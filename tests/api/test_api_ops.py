"""GET /health, GET /metrics and the count of every HTTP request."""

from typing import Any

import httpx
import pytest

from support.assistant_factory import OWN_METRICS, Rig, asks_for, make_assistant, says
from support.fake_llm import PRIMARY
from support.metrics import COACH, MATCH, TEAM
from tacticlens_ai import __version__
from tacticlens_ai.auth import BackendAuthProvider, StaticTokenAuthProvider
from tacticlens_ai.gateway.schemas import MonthBudget
from tacticlens_ai.main import build_app
from tacticlens_ai.observability import Monitoring
from tacticlens_ai.observability.metrics import ServiceMetrics

TOKEN = "unit-test-token-coach"  # noqa: S105
BODY = {"team_id": TEAM, "match_id": MATCH, "question": "How intensively did we press?"}


class Service:
    def __init__(self, script: Any = None) -> None:
        self.metrics = ServiceMetrics((PRIMARY,))
        self.rig: Rig = make_assistant(script, observers=[self.metrics])
        self.app = build_app(
            auth_provider=StaticTokenAuthProvider({TOKEN: COACH}),
            assistant=self.rig.service,
            gateway=self.rig.h.gateway,
            monitoring=Monitoring(metrics=self.metrics),
        )

    async def request(self, method: str, path: str, **request: Any) -> httpx.Response:
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path, **request)

    def requests(self, route: str, method: str, status: str) -> float | None:
        labels = {"route": route, "method": method, "status": status}
        return self.metrics.registry.get_sample_value("tacticlens_http_requests_total", labels)


async def test_ob02_a_healthy_service_says_so_without_a_token_or_a_model_call() -> None:
    service = Service()

    response = await service.request("GET", "/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": __version__,
        "checks": {"usage_store": "ok"},
        "login": "development",
        "tracing": "off",
    }
    assert service.rig.client.calls == []


async def test_ob02_the_health_page_says_which_login_is_in_use() -> None:
    # scripts/check_stack.py: a service that does not ask the backend refuses a token too.
    service = Service()
    service.app.state.auth_provider = BackendAuthProvider("http://backend.test")

    assert (await service.request("GET", "/health")).json()["login"] == "backend"


@pytest.mark.parametrize("fault", [OSError("the path /secret/usage.sqlite3 is gone"), None])
async def test_ob02_without_the_usage_store_no_question_can_be_answered(
    fault: Exception | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = Service()
    monkeypatch.setattr("tacticlens_ai.api.ops.CHECK_SECONDS", 0.05)

    async def month_budget() -> MonthBudget:
        if fault is None:
            import asyncio

            await asyncio.sleep(30)  # a store that hangs
        raise fault or AssertionError

    monkeypatch.setattr(service.rig.h.gateway, "month_budget", month_budget)

    response = await service.request("GET", "/health")
    page = await service.request("GET", "/metrics")

    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"
    assert response.json()["checks"] == {"usage_store": "failed"}
    assert "secret" not in response.text
    # The metrics are still there; they show the fault.
    assert page.status_code == 200
    assert "tacticlens_usage_store_up 0.0" in page.text
    assert "tacticlens_llm_month_cost_usd NaN" in page.text


async def test_ob02_a_store_that_can_only_be_read_is_not_healthy() -> None:
    # A full disk. Every question has to write first, so every question fails.
    service = Service()
    service.rig.h.store._db.execute("PRAGMA query_only = ON")

    response = await service.request("GET", "/health")
    page = await service.request("GET", "/metrics")

    assert response.status_code == 503
    assert "tacticlens_usage_store_up 0.0" in page.text


async def test_ob03_the_metrics_page_shows_a_question_that_was_answered() -> None:
    service = Service({PRIMARY: [asks_for(OWN_METRICS), says("A PPDA of 9.8.")]})
    await service.request(
        "POST", "/assistant/ask", json=BODY, headers={"Authorization": f"Bearer {TOKEN}"}
    )

    page = await service.request("GET", "/metrics")

    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/plain")
    for line in (
        f'tacticlens_llm_calls_total{{model="{PRIMARY}",purpose="assistant",status="ok"}} 2.0',
        'tacticlens_assistant_questions_total{purpose="assistant",status="answered"} 1.0',
        'tacticlens_http_requests_total{method="POST",route="/assistant/ask",status="200"} 1.0',
        "tacticlens_llm_month_cost_usd 0.0014",
        "tacticlens_llm_month_limit_usd 100.0",
        "tacticlens_usage_store_up 1.0",
    ):
        assert line in page.text.splitlines(), line


async def test_ob03_every_request_is_counted_under_the_path_of_its_route() -> None:
    service = Service()

    await service.request("POST", "/assistant/ask", json=BODY)  # no token
    await service.request("GET", "/assistant/ask")  # wrong method
    for path in ("/no/such/page/1", "/no/such/page/2"):
        await service.request("GET", path)
    await service.request("BREW", "/health")

    assert service.requests("/assistant/ask", "POST", "401") == 1
    assert service.requests("/assistant/ask", "GET", "405") == 1
    # What a stranger types into the address line makes no new series.
    assert service.requests("unmatched", "GET", "404") == 2
    assert service.requests("/health", "other", "405") == 1


async def test_ob03_the_time_of_a_request_is_measured() -> None:
    service = Service({PRIMARY: [asks_for(OWN_METRICS), says("A PPDA of 9.8.", delay=0.05)]})

    await service.request(
        "POST", "/assistant/ask", json=BODY, headers={"Authorization": f"Bearer {TOKEN}"}
    )

    seconds = service.metrics.registry.get_sample_value(
        "tacticlens_http_request_duration_seconds_sum",
        {"route": "/assistant/ask", "method": "POST"},
    )
    assert 0.04 < seconds < 5


async def test_ob03_a_request_that_breaks_is_counted_as_500(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = Service()

    async def broken(**question: Any) -> None:
        raise RuntimeError("a fault")

    monkeypatch.setattr(service.rig.service, "ask", broken)

    response = await service.request(
        "POST", "/assistant/ask", json=BODY, headers={"Authorization": f"Bearer {TOKEN}"}
    )

    assert response.status_code == 500
    assert service.requests("/assistant/ask", "POST", "500") == 1


async def test_ob02_the_operating_endpoints_are_not_part_of_the_public_api() -> None:
    paths = Service().app.openapi()["paths"]

    assert set(paths) == {"/assistant/ask", "/health"}
