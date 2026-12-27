"""EV-07: the cost cap of an evaluation run (evals/evaluation/metered.py).

Before a model call the most it can cost is held; the call is made only when that still
fits under the cap. The scripted provider and the prices are those of the gateway tests:
the primary model costs 2 US dollars per million input tokens and 10 per million output
tokens, so 100 input and 50 output tokens are 700 micro-USD.
"""

import asyncio
from collections.abc import Callable
from typing import Any

import pytest

from evaluation.metered import MeteredClient, worst_case_micro_usd
from support.fake_llm import LOCAL, PRIMARY, Crash, Fail, FakeLLMClient, Hang, Reply, Step
from support.gateway_factory import config_data
from tacticlens_ai.gateway import GatewayConfig
from tacticlens_ai.gateway.cost import cost_micro_usd
from tacticlens_ai.gateway.llm import ModelCall, ProviderError

MODELS = GatewayConfig.model_validate(config_data()).models
ANSWER = 700  # micro-USD of one scripted answer


def call(model: str = PRIMARY, text: str = "question", **changes: Any) -> ModelCall:
    values: dict[str, Any] = {
        "model": model,
        "api_base": "https://example.invalid",
        "messages": [{"role": "user", "content": text}],
        "tools": None,
        "max_tokens": 500,
        "timeout": 5.0,
    }
    return ModelCall(**{**values, **changes})


WORST = worst_case_micro_usd(MODELS["primary"], call())


def metered(*steps: Step, cap: int, model: str = PRIMARY) -> tuple[MeteredClient, FakeLLMClient]:
    inner = FakeLLMClient({model: list(steps)})
    return MeteredClient(inner, models=MODELS.values(), cap_micro_usd=cap), inner


async def outcomes(client: MeteredClient, *calls: ModelCall) -> list[str]:
    async def one(made: ModelCall) -> str:
        try:
            return (await client.complete(made)).text
        except ProviderError as error:
            return error.kind

    return list(await asyncio.gather(*map(one, calls)))


@pytest.mark.parametrize("text", ["question", "ışığı açtın mı? " * 50, "日本語" * 100])
def test_ev07_the_worst_case_covers_every_token_a_call_can_use(text: str) -> None:
    made = call(text=text, tools=[{"type": "function", "function": {"name": "ı" * 40}}])
    # No tokenizer makes more tokens than there are bytes in the text it reads.
    size = len(text.encode()) + 80
    most = cost_micro_usd(MODELS["primary"], input_tokens=size, output_tokens=500)
    assert worst_case_micro_usd(MODELS["primary"], made) > most


async def test_ev07_a_call_that_fits_is_made_and_counted_with_its_real_cost() -> None:
    client, inner = metered(Reply("yes"), cap=WORST)
    assert await outcomes(client, call()) == ["yes"]
    assert (client.spent_micro_usd, client.cap_reached) == (ANSWER, False)
    assert len(inner.calls) == 1


async def test_ev07_a_call_that_could_pass_the_cap_is_not_made() -> None:
    client, inner = metered(Reply("yes"), cap=WORST - 1)
    assert await outcomes(client, call()) == ["bad_request"]  # a kind that is not tried again
    assert client.cap_reached
    assert client.spent_micro_usd == 0
    assert inner.calls == []


async def test_ev07_after_the_cap_is_reached_nothing_is_asked_any_more() -> None:
    client, inner = metered(Reply("yes"), cap=WORST)
    long = call(text="x" * 5000)
    assert await outcomes(client, long) == ["bad_request"]
    assert await outcomes(client, call()) == ["bad_request"]  # it alone would have fitted
    assert inner.calls == []


async def test_ev07_a_call_waits_for_the_calls_in_flight_before_it_is_refused() -> None:
    # Two worst cases do not fit, but the first call turns out far cheaper.
    client, inner = metered(Reply("one", delay=0.02), Reply("two"), cap=WORST + ANSWER)
    assert await outcomes(client, call(), call()) == ["one", "two"]
    assert client.spent_micro_usd == 2 * ANSWER
    assert not client.cap_reached
    assert len(inner.calls) == 2


async def test_ev07_many_calls_at_once_never_pass_the_cap() -> None:
    cap = 2 * WORST + 5 * ANSWER
    client, inner = metered(*[Reply("ok", delay=0.001)] * 50, cap=cap)
    results = await outcomes(client, *[call()] * 50)
    assert client.spent_micro_usd == len(inner.calls) * ANSWER <= cap
    assert client.cap_reached
    assert results.count("ok") == len(inner.calls) < 50
    assert results.count("ok") + results.count("bad_request") == 50


@pytest.mark.parametrize("kind", ["rate_limited", "auth", "not_found", "bad_request"])
async def test_ev07_a_call_the_provider_refused_costs_nothing(kind: Any) -> None:
    client, _ = metered(Fail(kind), cap=WORST)
    assert await outcomes(client, call()) == [kind]
    assert client.spent_micro_usd == 0


@pytest.mark.parametrize("kind", ["timeout", "connection", "server_error", "incomplete"])
async def test_ev07_a_call_that_may_have_been_charged_counts_in_full(kind: Any) -> None:
    client, _ = metered(Fail(kind), cap=2 * WORST)
    assert await outcomes(client, call()) == [kind]
    assert client.spent_micro_usd == WORST


@pytest.mark.parametrize(
    "step", [Reply("x", input_tokens=None), Reply("x", output_tokens=None)], ids=["in", "out"]
)
async def test_ev07_an_answer_without_token_counts_counts_in_full(step: Step) -> None:
    client, _ = metered(step, cap=WORST)
    assert await outcomes(client, call()) == ["x"]
    assert client.spent_micro_usd == WORST


async def test_ev07_a_call_that_is_cancelled_counts_in_full_and_blocks_nobody() -> None:
    client, _ = metered(Hang(), Reply("next"), cap=2 * WORST)
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.01):
            await client.complete(call())
    assert client.spent_micro_usd == WORST
    assert await outcomes(client, call()) == ["next"]


async def test_ev07_a_fault_of_the_client_counts_in_full() -> None:
    client, _ = metered(Crash(RuntimeError("x")), cap=WORST)
    with pytest.raises(RuntimeError):
        await client.complete(call())
    assert client.spent_micro_usd == WORST


async def test_ev07_a_free_model_needs_no_budget() -> None:
    client, _ = metered(Reply("free"), cap=0, model=LOCAL)
    assert await outcomes(client, call(LOCAL)) == ["free"]
    assert client.spent_micro_usd == 0


async def test_ev07_a_model_without_a_price_is_not_called() -> None:
    client, inner = metered(cap=10**9)
    with pytest.raises(ValueError, match="price"):
        await client.complete(call("anthropic/unknown"))
    assert inner.calls == []


@pytest.mark.parametrize("status", [500, 529])
async def test_ev07_an_http_error_of_the_provider_is_not_charged(status: int) -> None:
    error = ProviderError("server_error", "overloaded", http_status=status)
    client, _ = metered(Crash(error), cap=WORST)
    assert await outcomes(client, call()) == ["server_error"]
    assert client.spent_micro_usd == 0


async def test_the_calls_of_a_question_are_noted_for_that_question_only() -> None:
    client, _ = metered(*[Reply("a", delay=0.01)] * 3, cap=10**9)

    async def question(ask: Callable[[], Any], calls: int) -> tuple[int, int, list[str]]:
        with client.question() as log:
            for _ in range(calls):
                await ask()
        return len(log.calls), log.cost_micro_usd, [answer.text for _, answer in log.calls]

    first, second = await asyncio.gather(
        question(lambda: client.complete(call()), 2), question(lambda: client.complete(call()), 1)
    )
    assert first == (2, 2 * ANSWER, ["a", "a"])
    assert second == (1, ANSWER, ["a"])


async def test_the_time_a_question_waits_for_the_cap_is_noted() -> None:
    client, _ = metered(Reply("one", delay=0.05), Reply("two"), cap=WORST + ANSWER)
    waited: dict[str, float] = {}

    async def ask(name: str) -> None:
        with client.question() as log:
            await outcomes(client, call())
        waited[name] = log.waited_seconds

    await asyncio.gather(ask("first"), ask("second"))
    assert waited["first"] == 0
    assert waited["second"] >= 0.04
