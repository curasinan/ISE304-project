"""The Prometheus metrics of the service."""

import re
from typing import Any, get_args

import pytest

from support.assistant_factory import OWN_METRICS, asks_for, make_assistant, says
from support.assistant_factory import ask as ask_assistant
from support.fake_llm import CHEAP, LOCAL, PRIMARY, Fail, Reply
from support.gateway_factory import ONE_REQUEST, ask, config_data, make_gateway
from support.metrics import MATCH, PLAYER, TEAM
from tacticlens_ai.api.assistant import router as assistant_router
from tacticlens_ai.assistant import errors as assistant_errors
from tacticlens_ai.assistant.errors import RoleNotAllowed
from tacticlens_ai.assistant.schemas import AssistantAnswer
from tacticlens_ai.gateway import QuotaExceeded
from tacticlens_ai.gateway import errors as gateway_errors
from tacticlens_ai.gateway.llm import ErrorKind
from tacticlens_ai.gateway.schemas import MonthBudget
from tacticlens_ai.observability.events import RequestFinished
from tacticlens_ai.observability.metrics import ERROR_KINDS, OUTCOMES, ServiceMetrics
from tacticlens_ai.tools.base import MetricsUnavailable
from tacticlens_ai.usage import UsageRecord

MODELS = (PRIMARY, CHEAP, LOCAL)


def value(metrics: ServiceMetrics, name: str, **labels: str) -> float | None:
    return metrics.registry.get_sample_value(name, labels)


async def test_ob03_calls_tokens_cost_and_time_are_counted_per_model() -> None:
    metrics = ServiceMetrics(MODELS)
    h = make_gateway({PRIMARY: [Reply(), Fail("rate_limited"), Reply()]}, observers=[metrics])

    await h.gateway.complete(ask())
    await h.gateway.complete(ask())

    call = {"model": PRIMARY, "purpose": "assistant"}
    assert value(metrics, "tacticlens_llm_calls_total", **call, status="ok") == 2
    assert value(metrics, "tacticlens_llm_calls_total", **call, status="provider_error") == 1
    assert value(metrics, "tacticlens_llm_tokens_total", **call, direction="input") == 200
    assert value(metrics, "tacticlens_llm_tokens_total", **call, direction="output") == 100
    cost = value(metrics, "tacticlens_llm_cost_usd_total", **call)
    assert cost == pytest.approx(2 * ONE_REQUEST / 1_000_000)
    assert value(metrics, "tacticlens_llm_call_duration_seconds_count", model=PRIMARY) == 3
    errors = "tacticlens_llm_errors_total"
    assert value(metrics, errors, model=PRIMARY, kind="rate_limited") == 1


async def test_ob03_a_question_is_counted_by_its_outcome() -> None:
    metrics = ServiceMetrics(MODELS)
    answers = [asks_for(OWN_METRICS), says("A PPDA of 9.8.")]
    rig = make_assistant({PRIMARY: Fail("auth"), LOCAL: answers}, observers=[metrics])

    await ask_assistant(rig)

    questions = "tacticlens_assistant_questions_total"
    assert value(metrics, questions, purpose="assistant", status="answered") == 1
    fallbacks = "tacticlens_assistant_fallbacks_total"
    assert value(metrics, fallbacks, purpose="assistant") == 1
    seconds = "tacticlens_assistant_question_duration_seconds"
    assert value(metrics, f"{seconds}_count", purpose="assistant") == 1
    # NFR-05 asks for 10 seconds, so the histogram has to have a boundary there.
    assert value(metrics, f"{seconds}_bucket", purpose="assistant", le="10.0") == 1


async def test_ob03_a_question_refused_before_any_model_is_no_answer_time() -> None:
    metrics = ServiceMetrics(MODELS)
    rig = make_assistant(observers=[metrics])

    with pytest.raises(RoleNotAllowed):
        await ask_assistant(rig, ctx=PLAYER)

    questions = "tacticlens_assistant_questions_total"
    assert value(metrics, questions, purpose="assistant", status="forbidden") == 1
    seconds = "tacticlens_assistant_question_duration_seconds_count"
    assert value(metrics, seconds, purpose="assistant") == 0


async def test_ob03_a_refusal_by_the_quota_is_counted() -> None:
    metrics = ServiceMetrics(MODELS)
    h = make_gateway(observers=[metrics])
    await h.store.set_quota("t-01", 0, "admin")

    with pytest.raises(QuotaExceeded):
        await h.gateway.complete(ask())

    refusals = "tacticlens_llm_quota_refusals_total"
    assert value(metrics, refusals, purpose="assistant", scope="team") == 1
    assert value(metrics, refusals, purpose="assistant", scope="system") == 0


async def test_ob03_a_refusal_by_the_limit_of_all_teams_is_counted_as_such() -> None:
    metrics = ServiceMetrics(MODELS)
    config = config_data()
    config["quota"]["system_monthly_usd"] = "0.0001"
    config["quota"]["default_team_monthly_usd"] = "0.0001"
    h = make_gateway(config=config, observers=[metrics])
    await h.store.set_quota("t-01", 5_000_000, "admin")

    with pytest.raises(QuotaExceeded):
        await h.gateway.complete(ask())

    refusals = "tacticlens_llm_quota_refusals_total"
    assert value(metrics, refusals, purpose="assistant", scope="system") == 1


async def test_ob03_a_lost_usage_record_is_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    # The alert UsageRecordsLost watches this number.
    metrics = ServiceMetrics(MODELS)
    h = make_gateway(observers=[metrics])

    async def fail(row: UsageRecord) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(h.store, "record", fail)

    await h.gateway.complete(ask())

    assert value(metrics, "tacticlens_usage_records_lost_total") == 1


def test_ob03_what_can_happen_is_zero_before_it_happens() -> None:
    # A series that starts at 1 has no increase for Prometheus: the first error of a
    # day would not show.
    metrics = ServiceMetrics(MODELS)

    calls = "tacticlens_llm_calls_total"
    assert value(metrics, calls, model=LOCAL, purpose="assistant", status="timeout") == 0
    assert value(metrics, "tacticlens_llm_errors_total", model=PRIMARY, kind="auth") == 0
    questions = "tacticlens_assistant_questions_total"
    assert value(metrics, questions, purpose="assistant", status="ungrounded_answer") == 0
    assert value(metrics, "tacticlens_usage_records_lost_total") == 0


def test_ob03_every_way_to_fail_or_to_end_has_a_series_from_the_start() -> None:
    assert set(ERROR_KINDS) == {*get_args(ErrorKind), "abandoned"}

    codes = {
        error.code
        for module in (assistant_errors, gateway_errors)
        for error in vars(module).values()
        if isinstance(error, type) and issubclass(error, Exception)
    }
    answers = get_args(AssistantAnswer.model_fields["status"].annotation)
    # The two base classes are never raised; an unknown model stops the start of the service.
    never = {"assistant_error", "gateway_error", "invalid_request"}
    assert set(OUTCOMES) == (codes - never) | {
        *answers,
        MetricsUnavailable.code,
        "cancelled",
        "internal_error",
    }


def test_ob03_every_documented_answer_of_the_assistant_has_a_series_from_the_start() -> None:
    metrics = ServiceMetrics(MODELS)
    (route,) = [r for r in assistant_router.routes if r.path == "/assistant/ask"]
    labels = {"route": route.path, "method": "POST"}

    for status in ("200", *(str(status) for status in route.responses)):
        requests = value(metrics, "tacticlens_http_requests_total", **labels, status=status)
        assert requests == 0, status
    assert value(metrics, "tacticlens_http_request_duration_seconds_count", **labels) == 0


async def test_ob03_times_are_in_seconds_and_are_those_of_the_question_and_its_calls() -> None:
    metrics = ServiceMetrics(MODELS)
    slow = says("A PPDA of 9.8.", delay=0.05)
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), slow]}, observers=[metrics])

    await ask_assistant(rig)

    call = value(metrics, "tacticlens_llm_call_duration_seconds_sum", model=PRIMARY)
    question = value(
        metrics, "tacticlens_assistant_question_duration_seconds_sum", purpose="assistant"
    )
    assert 0.04 < call < 5
    assert 0.04 < question < 5
    # Claude answered, so nothing started again on the local model.
    assert value(metrics, "tacticlens_assistant_fallbacks_total", purpose="assistant") == 0


def test_ob03_requests_are_counted_by_route_and_status() -> None:
    metrics = ServiceMetrics(MODELS)

    metrics.request_finished(
        RequestFinished(route="/assistant/ask", method="POST", status=200, seconds=2.5)
    )

    labels = {"route": "/assistant/ask", "method": "POST"}
    assert value(metrics, "tacticlens_http_requests_total", **labels, status="200") == 1
    assert value(metrics, "tacticlens_http_request_duration_seconds_sum", **labels) == 2.5


def test_ob03_the_month_is_shown_in_dollars_and_disappears_when_it_is_unknown() -> None:
    metrics = ServiceMetrics(MODELS)

    metrics.show_month(
        MonthBudget(month="2026-12", spent_micro_usd=2_500_000, limit_micro_usd=45_000_000)
    )
    assert value(metrics, "tacticlens_llm_month_cost_usd") == 2.5
    assert value(metrics, "tacticlens_llm_month_limit_usd") == 45.0
    assert value(metrics, "tacticlens_usage_store_up") == 1

    # An old value would look like a fresh one.
    metrics.show_month(None)
    assert str(value(metrics, "tacticlens_llm_month_cost_usd")) == "nan"
    assert value(metrics, "tacticlens_usage_store_up") == 0


async def test_ob08_no_label_names_a_person_a_team_or_a_match() -> None:
    metrics = ServiceMetrics(MODELS)
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS), says("A PPDA of 9.8.")]}, observers=[metrics]
    )
    await ask_assistant(rig, question="How did Emre Demir play?")

    text, content_type = metrics.render(accept="")

    assert content_type.startswith("text/plain")
    page = text.decode("utf-8")
    labels = set(re.findall(r'[{,](\w+)="', page))
    assert labels <= {
        "model",
        "purpose",
        "status",
        "kind",
        "direction",
        "scope",
        "route",
        "method",
        "le",
        "implementation",
        "major",
        "minor",
        "patchlevel",
        "version",
        "generation",
    }
    for secret in (TEAM, MATCH, "u-01", "Emre"):
        assert f'"{secret}"' not in page


async def test_ob03_two_services_in_one_process_do_not_share_their_numbers() -> None:
    first, second = ServiceMetrics(MODELS), ServiceMetrics(MODELS)
    h = make_gateway(observers=[first])

    await h.gateway.complete(ask())

    call: dict[str, Any] = {"model": PRIMARY, "purpose": "assistant", "status": "ok"}
    assert value(first, "tacticlens_llm_calls_total", **call) == 1
    assert value(second, "tacticlens_llm_calls_total", **call) == 0
