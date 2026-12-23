"""Gateway: routing, bounded retry, fallback to the local model, input limit.

Scenarios GW-01, 03, 04, 06, 10, 11, 12 and 17.
"""

import logging
import math

import pytest
from pydantic import ValidationError

from support.fake_llm import CHEAP, LOCAL, PRIMARY, Fail, Hang, Reply
from support.gateway_factory import (
    DEFAULT_TIMEOUT,
    FAST_TIMEOUT,
    ONE_REQUEST,
    ask,
    config_data,
    in_flight,
    make_gateway,
)
from tacticlens_ai.gateway import (
    AllModelsFailed,
    InputTooLarge,
    ProviderRejected,
    UnknownModel,
)
from tacticlens_ai.gateway.llm import ToolCall

QUESTION = "What was our PPDA in this match?"


async def test_gw01_valid_request_returns_the_answer_and_stores_a_usage_record() -> None:
    h = make_gateway({PRIMARY: Reply(text="PPDA was 9.4.")})

    result = await h.gateway.complete(ask())

    assert result.text == "PPDA was 9.4."
    assert result.model == "primary"
    assert result.provider_model == PRIMARY
    assert result.fallback_used is False
    assert (result.input_tokens, result.output_tokens) == (100, 50)
    assert result.cost_micro_usd == ONE_REQUEST
    rows = await h.store.list_records()
    assert [(row.request_id, row.status, row.model) for row in rows] == [
        (result.request_id, "ok", PRIMARY)
    ]


async def test_gw01_the_call_carries_the_configured_model_address_timeout_and_token_limit() -> None:
    h = make_gateway()

    await h.gateway.complete(ask(max_tokens=300))

    (call,) = h.client.calls
    assert call.model == PRIMARY
    assert call.api_base == "https://api.anthropic.com"
    assert call.timeout == DEFAULT_TIMEOUT
    assert call.max_tokens == 300
    assert call.messages == [{"role": "user", "content": QUESTION}]


async def test_gw01_token_limit_has_a_default_and_a_ceiling() -> None:
    h = make_gateway()

    await h.gateway.complete(ask())
    await h.gateway.complete(ask(max_tokens=1_000_000))

    assert [call.max_tokens for call in h.client.calls] == [1024, 4096]


async def test_gw01_tool_definitions_go_out_and_tool_calls_come_back_unchanged() -> None:
    tools = [{"type": "function", "function": {"name": "team_metrics", "parameters": {}}}]
    wanted = ToolCall(id="call_1", name="team_metrics", arguments='{"match_id": "m-001"}')
    h = make_gateway({PRIMARY: Reply(text="", tool_calls=(wanted,))})

    result = await h.gateway.complete(ask(tools=tools))

    assert h.client.calls[0].tools == tools
    assert result.tool_calls == (wanted,)
    assert result.message["tool_calls"][0]["function"]["name"] == "team_metrics"


async def test_gw01_the_cheap_alias_is_routed_to_the_cheap_model() -> None:
    h = make_gateway()

    result = await h.gateway.complete(ask(model="cheap"))

    assert [call.model for call in h.client.calls] == [CHEAP]
    assert result.provider_model == CHEAP
    assert result.cost_micro_usd == 35  # 100 x 0.10 + 50 x 0.50


async def test_gw01_an_unknown_model_alias_is_refused_before_any_call() -> None:
    h = make_gateway()

    with pytest.raises(UnknownModel, match="claude-opus"):
        await h.gateway.complete(ask(model="claude-opus"))

    assert h.client.calls == []
    assert await h.store.list_records() == []


async def test_gw03_rate_limit_is_retried_a_bounded_number_of_times_then_local_answers() -> None:
    h = make_gateway({PRIMARY: Fail("rate_limited"), LOCAL: Reply(text="from local")})

    result = await h.gateway.complete(ask())

    assert len(h.client.calls_to(PRIMARY)) == 3  # the first call and two retries
    assert len(h.client.calls_to(LOCAL)) == 1
    assert h.sleeps == [0.5, 2.0]  # the configured waits between the tries
    assert result.text == "from local"
    assert result.fallback_used is True
    assert result.model == "local"


async def test_gw03_a_retry_that_succeeds_needs_no_fallback() -> None:
    h = make_gateway({PRIMARY: [Fail("rate_limited"), Reply(text="second try")]})

    result = await h.gateway.complete(ask())

    assert result.text == "second try"
    assert result.fallback_used is False
    assert h.client.calls_to(LOCAL) == []
    rows = await h.store.list_records()
    assert [(row.attempt_no, row.status) for row in rows] == [(1, "provider_error"), (2, "ok")]
    assert {row.request_id for row in rows} == {result.request_id}


async def test_gw03_the_number_of_retries_is_a_setting() -> None:
    data = config_data()
    data["models"]["primary"]["max_retries"] = 0
    h = make_gateway({PRIMARY: Fail("rate_limited")}, config=data)

    result = await h.gateway.complete(ask())

    assert len(h.client.calls_to(PRIMARY)) == 1
    assert h.sleeps == []
    assert result.fallback_used is True


@pytest.mark.parametrize("kind", ["server_error", "connection"])
async def test_gw03_server_and_connection_errors_are_retried_like_a_rate_limit(kind: str) -> None:
    h = make_gateway({PRIMARY: Fail(kind)})

    result = await h.gateway.complete(ask())

    assert len(h.client.calls_to(PRIMARY)) == 3
    assert result.fallback_used is True


async def test_gw04_a_timeout_falls_back_to_the_local_model_and_the_answer_says_so() -> None:
    h = make_gateway(
        {PRIMARY: Hang(), LOCAL: Reply(text="from local")}, timeout_seconds=FAST_TIMEOUT
    )

    result = await h.gateway.complete(ask())

    assert result.text == "from local"
    assert result.fallback_used is True
    assert result.provider_model == LOCAL
    # A timed-out call has already used up the whole time limit: it is not tried again.
    assert len(h.client.calls_to(PRIMARY)) == 1
    assert h.sleeps == []


async def test_gw04_a_timed_out_call_is_recorded_with_an_estimated_cost() -> None:
    h = make_gateway({PRIMARY: Hang()}, timeout_seconds=FAST_TIMEOUT)

    result = await h.gateway.complete(ask())

    timed_out, answered = await h.store.list_records()
    assert (timed_out.status, timed_out.error_kind) == ("timeout", "timeout")
    assert timed_out.cost_estimated is True
    # The provider may have read the prompt: one token per three characters, at the input price.
    assert timed_out.cost_micro_usd == math.ceil(len(QUESTION) / 3) * 2
    assert (timed_out.input_tokens, timed_out.output_tokens) == (None, None)
    assert (answered.status, answered.model, answered.cost_micro_usd) == ("ok", LOCAL, 0)
    assert result.cost_micro_usd == timed_out.cost_micro_usd
    assert result.cost_estimated is True  # a part of this cost is an estimate


async def test_gw04_the_fallback_call_uses_the_settings_of_the_local_model() -> None:
    h = make_gateway({PRIMARY: Fail("connection")})

    await h.gateway.complete(ask(max_tokens=300))

    (call,) = h.client.calls_to(LOCAL)
    assert call.api_base == "http://localhost:11434"
    assert call.max_tokens == 300
    assert call.messages == [{"role": "user", "content": QUESTION}]


async def test_gw10_when_both_models_fail_there_is_an_error_and_no_answer() -> None:
    h = make_gateway({PRIMARY: Fail("server_error"), LOCAL: Fail("connection")})

    with pytest.raises(AllModelsFailed) as caught:
        await h.gateway.complete(ask())

    assert caught.value.failures == ((PRIMARY, "server_error"), (LOCAL, "connection"))
    rows = await h.store.list_records()
    assert [row.status for row in rows] == ["provider_error"] * 4  # 3 primary, 1 local
    assert all(row.cost_micro_usd == 0 for row in rows)


async def test_gw10_a_local_model_that_hangs_is_cut_off_too() -> None:
    h = make_gateway({PRIMARY: Fail("connection"), LOCAL: Hang()}, timeout_seconds=FAST_TIMEOUT)

    with pytest.raises(AllModelsFailed):
        await h.gateway.complete(ask())

    assert len(h.client.calls_to(LOCAL)) == 1


async def test_gw11_a_request_the_provider_rejects_is_not_retried_and_not_sent_to_local() -> None:
    h = make_gateway({PRIMARY: Fail("bad_request")})

    with pytest.raises(ProviderRejected):
        await h.gateway.complete(ask())

    assert len(h.client.calls) == 1
    assert h.sleeps == []
    (row,) = await h.store.list_records()
    assert (row.status, row.error_kind, row.cost_micro_usd) == ("rejected", "bad_request", 0)


async def test_gw12_a_provider_authentication_error_goes_to_local_without_a_retry(
    caplog: pytest.LogCaptureFixture,
) -> None:
    h = make_gateway({PRIMARY: Fail("auth"), LOCAL: Reply(text="from local")})

    with caplog.at_level(logging.WARNING, logger="tacticlens_ai.gateway"):
        result = await h.gateway.complete(ask())

    assert len(h.client.calls_to(PRIMARY)) == 1
    assert h.sleeps == []
    assert result.text == "from local"
    assert result.fallback_used is True
    alerts = [r for r in caplog.records if getattr(r, "alert", None) == "provider_auth_failed"]
    assert len(alerts) == 1
    assert alerts[0].levelno == logging.ERROR


async def test_gw12_other_provider_errors_raise_no_alert(caplog: pytest.LogCaptureFixture) -> None:
    h = make_gateway({PRIMARY: Fail("rate_limited")})

    with caplog.at_level(logging.WARNING, logger="tacticlens_ai.gateway"):
        await h.gateway.complete(ask())

    assert [r for r in caplog.records if getattr(r, "alert", None)] == []


async def test_gw17_an_evaluation_run_gets_no_answer_from_the_local_model() -> None:
    h = make_gateway({PRIMARY: Fail("server_error")})

    with pytest.raises(AllModelsFailed) as caught:
        await h.gateway.complete(ask(purpose="evaluation"))

    assert h.client.calls_to(LOCAL) == []
    assert caught.value.failures == ((PRIMARY, "server_error"),)


async def test_gw17_a_caller_can_switch_the_fallback_off() -> None:
    h = make_gateway({PRIMARY: Hang()}, timeout_seconds=FAST_TIMEOUT)

    with pytest.raises(AllModelsFailed):
        await h.gateway.complete(ask(allow_fallback=False))

    assert h.client.calls_to(LOCAL) == []


async def test_gw17_the_local_model_can_be_asked_for_directly() -> None:
    h = make_gateway({LOCAL: Reply(text="local on purpose")})

    result = await h.gateway.complete(ask(model="local"))

    assert result.text == "local on purpose"
    assert result.fallback_used is False
    assert h.client.calls_to(PRIMARY) == []


async def test_gw06_input_that_is_too_long_is_rejected_before_any_model_is_called() -> None:
    h = make_gateway()

    with pytest.raises(InputTooLarge) as caught:
        await h.gateway.complete(ask(messages=[{"role": "user", "content": "x" * 2001}]))

    assert (caught.value.limit_chars, caught.value.actual_chars) == (2000, 2001)
    assert "2000" in str(caught.value)
    assert h.client.calls == []
    assert await h.store.list_records() == []
    assert await in_flight(h) == 0


async def test_gw06_input_at_the_limit_is_accepted() -> None:
    h = make_gateway()

    await h.gateway.complete(ask(messages=[{"role": "user", "content": "x" * 2000}]))

    assert len(h.client.calls) == 1


async def test_gw06_every_message_and_the_tool_definitions_count_as_input() -> None:
    h = make_gateway()
    messages = [
        {"role": "system", "content": "s" * 700},
        {"role": "user", "content": "u" * 700},
        {"role": "tool", "tool_call_id": "call_1", "content": "t" * 500},
    ]
    tools = [{"type": "function", "function": {"name": "n" * 200, "parameters": {}}}]

    await h.gateway.complete(ask(messages=messages))  # 1900 characters: accepted
    with pytest.raises(InputTooLarge):
        await h.gateway.complete(ask(messages=messages, tools=tools))

    assert len(h.client.calls) == 1


async def test_gw06_earlier_tool_calls_and_structured_content_count_as_input() -> None:
    h = make_gateway()
    tool_call = {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "a" * 2100}}
    with_tool_call = [
        {"role": "user", "content": "short"},
        {"role": "assistant", "content": "", "tool_calls": [tool_call]},
    ]
    with_blocks = [{"role": "user", "content": [{"type": "text", "text": "b" * 2100}]}]

    for messages in (with_tool_call, with_blocks):
        with pytest.raises(InputTooLarge):
            await h.gateway.complete(ask(messages=messages))

    assert h.client.calls == []


async def test_gw06_every_field_of_a_message_counts_as_input() -> None:
    h = make_gateway()
    with_name = [{"role": "user", "content": "hi", "name": "n" * 2100}]
    thinking = {"type": "thinking", "thinking": "t" * 1500, "signature": "s" * 700}
    with_thinking = [
        {"role": "user", "content": "short"},
        # What a model's own answer looks like when it is sent back unchanged.
        {"role": "assistant", "content": "", "thinking_blocks": [thinking]},
    ]

    for messages in (with_name, with_thinking):
        with pytest.raises(InputTooLarge):
            await h.gateway.complete(ask(messages=messages))

    assert h.client.calls == []


async def test_gw06_thinking_that_a_message_holds_twice_counts_once() -> None:
    # LiteLLM repeats the thinking of Claude in fields that are not sent back to the provider.
    text = "t" * 1200
    blocks = [{"type": "thinking", "thinking": text, "signature": "s" * 300}]
    answer = {
        "role": "assistant",
        "content": "",
        "thinking_blocks": blocks,
        "reasoning_content": text,
        "provider_specific_fields": {"thinking_blocks": blocks},
    }
    h = make_gateway({PRIMARY: Reply(text="ok")})  # the limit is 2000 characters

    await h.gateway.complete(ask(messages=[{"role": "user", "content": "short"}, answer]))

    (call,) = h.client.calls
    assert call.messages[1] == answer  # sent on as it is


async def test_gw06_thinking_without_blocks_still_counts() -> None:
    h = make_gateway()
    answer = {"role": "assistant", "content": "", "reasoning_content": "t" * 2100}

    with pytest.raises(InputTooLarge):
        await h.gateway.complete(ask(messages=[answer]))


async def test_gw04_the_gateway_tells_a_caller_the_name_the_provider_uses_for_a_model() -> None:
    h = make_gateway()

    assert h.gateway.provider_model("primary") == PRIMARY
    assert h.gateway.provider_model("local") == LOCAL
    with pytest.raises(UnknownModel):
        h.gateway.provider_model("gpt")


async def test_gw10_a_fallback_model_that_rejects_the_request_is_one_more_failed_model() -> None:
    # For example: the local model was never pulled, and Ollama answers 404.
    h = make_gateway({PRIMARY: Fail("server_error"), LOCAL: Fail("bad_request")})

    with pytest.raises(AllModelsFailed) as caught:
        await h.gateway.complete(ask())

    assert caught.value.failures == ((PRIMARY, "server_error"), (LOCAL, "bad_request"))


async def test_gw17_an_evaluation_does_not_fall_back_when_the_configuration_says_nothing() -> None:
    data = config_data()
    del data["fallback"]
    h = make_gateway({PRIMARY: Fail("server_error")}, config=data)

    with pytest.raises(AllModelsFailed):
        await h.gateway.complete(ask(purpose="evaluation"))

    assert h.client.calls_to(LOCAL) == []


async def test_gw12_a_model_the_provider_does_not_know_falls_back_at_once_with_an_alert(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # HTTP 404: the model id in the configuration is wrong or retired. That is a fault of
    # the deployment, not of the request, so the user still gets an answer.
    h = make_gateway({PRIMARY: Fail("not_found")})

    with caplog.at_level(logging.WARNING, logger="tacticlens_ai.gateway"):
        result = await h.gateway.complete(ask())

    assert result.fallback_used is True
    assert len(h.client.calls_to(PRIMARY)) == 1  # the same call would get the same answer
    assert h.sleeps == []
    (alert,) = [r for r in caplog.records if getattr(r, "alert", None)]
    assert (alert.alert, alert.levelno, alert.model) == (
        "provider_model_missing",
        logging.ERROR,
        PRIMARY,
    )
    first, _ = await h.store.list_records()
    assert (first.status, first.error_kind, first.cost_micro_usd) == (
        "provider_error",
        "not_found",
        0,
    )


async def test_gw10_a_local_model_that_was_never_pulled_is_a_failed_model_with_an_alert(
    caplog: pytest.LogCaptureFixture,
) -> None:
    h = make_gateway({PRIMARY: Fail("timeout"), LOCAL: Fail("not_found")})

    with (
        caplog.at_level(logging.ERROR, logger="tacticlens_ai.gateway"),
        pytest.raises(AllModelsFailed) as caught,
    ):
        await h.gateway.complete(ask())

    assert caught.value.failures == ((PRIMARY, "timeout"), (LOCAL, "not_found"))
    assert [(r.alert, r.model) for r in caplog.records if getattr(r, "alert", None)] == [
        ("provider_model_missing", LOCAL)
    ]


async def test_gw04_the_local_model_has_its_own_time_limit_not_that_of_the_model_it_replaces() -> (
    None
):
    config = config_data()
    config["models"]["primary"]["timeout_seconds"] = FAST_TIMEOUT
    # The local model needs longer than the primary model would have been given.
    h = make_gateway({PRIMARY: Hang(), LOCAL: Reply(delay=4 * FAST_TIMEOUT)}, config=config)

    result = await h.gateway.complete(ask())

    assert result.fallback_used is True
    assert [call.timeout for call in h.client.calls] == [FAST_TIMEOUT, DEFAULT_TIMEOUT]


async def test_gw03_the_result_gives_the_time_of_the_whole_call_with_its_failed_attempts() -> None:
    slow_failure = Fail("server_error", delay=0.03)
    h = make_gateway({PRIMARY: [slow_failure, slow_failure, Reply()]})

    result = await h.gateway.complete(ask())

    assert result.latency_ms >= 50  # two failed attempts of 30 ms each came before the answer


async def test_gw10_a_rejection_names_the_provider_model_that_rejected() -> None:
    h = make_gateway({PRIMARY: Fail("bad_request")})

    with pytest.raises(ProviderRejected) as caught:
        await h.gateway.complete(ask())

    assert caught.value.model == PRIMARY


@pytest.mark.parametrize(
    "changes",
    [{"messages": []}, {"max_tokens": 0}, {"team_id": ""}, {"user_id": ""}],
    ids=["no message", "no room for an answer", "no team", "no user"],
)
def test_gw01_a_request_that_charges_nobody_or_asks_nothing_cannot_be_built(
    changes: dict,
) -> None:
    with pytest.raises(ValidationError):
        ask(**changes)


def test_gw04_the_gateway_tells_a_caller_which_model_would_answer_instead() -> None:
    # The assistant restarts a question on that model itself (see LLMRequest.allow_fallback).
    h = make_gateway()

    assert h.gateway.fallback_for("primary", "assistant") == "local"
    assert h.gateway.fallback_for("cheap", "report") == "local"
    assert h.gateway.fallback_for("local", "assistant") is None  # nothing behind the local model
    assert h.gateway.fallback_for("primary", "evaluation") is None  # an evaluation names its model
    with pytest.raises(UnknownModel):
        h.gateway.fallback_for("gpt", "assistant")
