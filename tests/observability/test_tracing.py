"""Traces in Langfuse: what they show, what they leave out, and that nobody waits for them.

That the traces arrive at the real service is scenario OB-04 and needs a real run.
"""

import asyncio
import json
import logging
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr, ValidationError

from support.assistant_factory import (
    OWN_METRICS,
    QUESTION,
    asks_for,
    assistant_config,
    make_assistant,
    says,
)
from support.assistant_factory import ask as ask_assistant
from support.fake_llm import LOCAL, PRIMARY, Fail, Hang
from support.gateway_factory import ask, config_data, make_gateway
from support.langfuse_stand_in import (
    SECRET,
    BrokenExporter,
    PromptServer,
    everything,
    keys,
    sent,
    tracing,
)
from support.metrics import COACH, MATCH, OUTSIDER, TEAM
from support.waiting import until
from tacticlens_ai.assistant.errors import Forbidden, UngroundedAnswer
from tacticlens_ai.observability.prompts import publish_prompt
from tacticlens_ai.observability.tracing import build_tracing, trace_id

GROUNDED = "Kartal SK pressed intensively: a PPDA of 9.8 with 54.3 % possession."
SCRIPT = [asks_for(OWN_METRICS), says(GROUNDED)]


def shown(span: ReadableSpan, name: str) -> Any:
    """An attribute of Langfuse; texts and numbers are stored as JSON."""
    value = (span.attributes or {}).get(f"langfuse.{name}")
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


async def test_a_question_is_one_trace_with_its_model_calls_in_it() -> None:
    exporter = InMemorySpanExporter()
    with tracing(exporter=exporter) as traces:
        rig = make_assistant({PRIMARY: list(SCRIPT)}, observers=[traces])
        answer = await ask_assistant(rig)
        question, first, second = sent(traces, exporter)

    # Whoever has the request ID of an answer finds its trace.
    assert {format(span.context.trace_id, "032x") for span in (question, first, second)} == {
        trace_id(answer.request_id)
    }
    assert first.parent.span_id == second.parent.span_id == question.context.span_id
    assert question.name == "assistant-question"
    assert shown(question, "observation.input") == QUESTION
    assert shown(question, "observation.output") == GROUNDED
    assert shown(question, "observation.metadata.status") == "answered"
    assert shown(question, "observation.metadata.request_id") == answer.request_id


async def test_a_model_call_shows_prompt_version_input_output_tokens_and_cost() -> None:
    exporter = InMemorySpanExporter()
    with tracing(exporter=exporter) as traces:
        rig = make_assistant({PRIMARY: list(SCRIPT)}, observers=[traces])
        await ask_assistant(rig)
        _, first, second = sent(traces, exporter)

    for call in (first, second):  # FR-38
        assert shown(call, "observation.type") == "generation"
        assert shown(call, "observation.model.name") == PRIMARY
        assert call.attributes["langfuse.version"] == rig.service.config.prompt_version
        assert shown(call, "observation.usage_details") == {"input": 100, "output": 50}
        assert shown(call, "observation.cost_details") == {"total": 0.0007}
        assert call.end_time >= call.start_time
    assert [m["role"] for m in shown(second, "observation.input")] == [
        "system",
        "user",
        "assistant",
        "tool",
    ]
    asked = shown(first, "observation.output")["tool_calls"]
    assert asked[0]["function"]["name"] == "team_metrics"
    assert shown(second, "observation.output")["content"] == GROUNDED


async def test_a_call_that_failed_shows_why() -> None:
    exporter = InMemorySpanExporter()
    config = config_data()
    config["models"]["primary"]["max_retries"] = 0
    with tracing(exporter=exporter) as traces:
        rig = make_assistant(
            {PRIMARY: Fail("rate_limited"), LOCAL: list(SCRIPT)},
            gateway_config=config,
            observers=[traces],
        )
        await ask_assistant(rig)
        question, failed, *local = sent(traces, exporter)

    assert shown(failed, "observation.level") == "ERROR"
    assert shown(failed, "observation.status_message") == "rate_limited"
    assert shown(question, "observation.metadata.fallback_used") is True
    assert [shown(call, "observation.model.name") for call in local] == [LOCAL, LOCAL]
    # The local model is free, and Langfuse must not guess a price for it.
    assert [shown(call, "observation.cost_details") for call in local] == [{"total": 0}] * 2


async def test_a_trace_has_what_is_needed_to_explain_an_answer() -> None:  # US-28
    exporter = InMemorySpanExporter()
    config = config_data()
    config["models"]["primary"]["max_retries"] = 1
    script = [Fail("rate_limited"), asks_for(OWN_METRICS), says("A PPDA of 7.7."), says(GROUNDED)]
    with tracing(exporter=exporter) as traces:
        rig = make_assistant({PRIMARY: script}, gateway_config=config, observers=[traces])
        answer = await ask_assistant(rig)
        question, *calls = sent(traces, exporter)
        # Nothing of a finished question stays in memory.
        assert (traces._questions, traces._calls) == ({}, {})

    about = {
        name: shown(question, f"observation.metadata.{name}")
        for name in ("model", "model_calls", "fallback_used", "tools", "ungrounded_numbers")
    }
    assert about == {
        "model": "claude-sonnet-5-6",
        "model_calls": 3,  # the repeated one is an attempt of the first
        "fallback_used": False,
        "tools": ["team_metrics"],
        "ungrounded_numbers": 1,
    }
    assert [shown(call, "observation.metadata.attempt") for call in calls] == [1, 2, 3, 4]
    for call in calls:
        assert shown(call, "observation.metadata.request_id") == answer.request_id
        assert shown(call, "observation.metadata.cost_estimated") is False


async def test_what_is_open_when_the_service_stops_is_sent_as_cancelled() -> None:
    # The web server stops the monitoring without waiting for a request that it cancelled.
    exporter = InMemorySpanExporter()
    with tracing(exporter=exporter) as traces:
        rig = make_assistant({PRIMARY: Hang()}, observers=[traces])
        asking = asyncio.create_task(ask_assistant(rig))
        await until(lambda: rig.client.calls)

        await asyncio.to_thread(traces.close)

        spans = {span.name: span for span in exporter.get_finished_spans()}
        asking.cancel()  # what it still reports comes too late, and does no harm
        with pytest.raises(asyncio.CancelledError):
            await asking

    assert set(spans) == {"assistant-question", "model-call"}
    for span in spans.values():
        assert shown(span, "observation.level") == "ERROR"
        assert shown(span, "observation.status_message") == "cancelled"
    assert shown(spans["assistant-question"], "observation.input") == QUESTION


async def test_an_answer_that_was_held_back_is_marked() -> None:
    exporter = InMemorySpanExporter()
    wrong = says("A PPDA of 7.7.")
    with tracing(exporter=exporter) as traces:
        rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), wrong, wrong]}, observers=[traces])
        with pytest.raises(UngroundedAnswer):
            await ask_assistant(rig)
        question, *calls = sent(traces, exporter)

    assert shown(question, "observation.level") == "ERROR"
    assert shown(question, "observation.status_message") == "ungrounded_answer"
    assert len(calls) == 3


async def test_a_question_refused_before_any_model_call_leaves_no_trace() -> None:
    exporter = InMemorySpanExporter()
    with tracing(exporter=exporter) as traces:
        rig = make_assistant(observers=[traces])
        with pytest.raises(Forbidden):
            await ask_assistant(rig, ctx=OUTSIDER)

        assert sent(traces, exporter) == []


async def test_a_call_outside_of_a_question_is_a_trace_of_its_own() -> None:
    exporter = InMemorySpanExporter()
    with tracing(exporter=exporter) as traces:
        h = make_gateway(observers=[traces])
        result = await h.gateway.complete(ask(purpose="report"))
        (call,) = sent(traces, exporter)

    assert format(call.context.trace_id, "032x") == trace_id(result.request_id)
    assert call.attributes["langfuse.trace.name"] == "report-call"
    assert list(call.attributes["langfuse.trace.tags"]) == ["report"]


LOGIN = "header.claims.signature"  # the token of the user


async def test_ob08_a_trace_names_no_user_no_team_no_match_and_no_secret() -> None:
    exporter = InMemorySpanExporter()
    signed = asks_for(
        OWN_METRICS,
        extra=(("thinking_blocks", [{"thinking": "hm", "signature": "c2lnbmF0dXJl"}]),),
    )
    with tracing(exporter=exporter) as traces:
        rig = make_assistant({PRIMARY: [signed, says(GROUNDED)]}, observers=[traces])
        await ask_assistant(rig, ctx=COACH.model_copy(update={"token": SecretStr(LOGIN)}))
        spans = sent(traces, exporter)

    text = everything(spans)
    assert QUESTION in text  # the search below would find the others
    for hidden in (f'"{TEAM}"', MATCH, COACH.user_id, SECRET, LOGIN, "c2lnbmF0dXJl"):
        assert hidden not in text, hidden


async def test_ob08_texts_can_be_kept_out_of_the_traces() -> None:
    exporter = InMemorySpanExporter()
    with tracing(exporter=exporter, TACTICLENS_TRACE_CONTENT="false") as traces:
        rig = make_assistant({PRIMARY: list(SCRIPT)}, observers=[traces])
        await ask_assistant(rig)
        spans = sent(traces, exporter)

    text = everything(spans)
    for hidden in (QUESTION, GROUNDED, "PPDA", rig.service.config.system_prompt):
        assert hidden not in text, hidden
    assert shown(spans[1], "observation.usage_details") == {"input": 100, "output": 50}
    assert spans[1].attributes["langfuse.version"] == rig.service.config.prompt_version


async def test_ob07_a_tracing_service_that_cannot_be_reached_costs_no_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with tracing(exporter=BrokenExporter()) as traces:
        rig = make_assistant({PRIMARY: list(SCRIPT)}, observers=[traces])
        answer = await ask_assistant(rig)
        traces.flush()

    assert answer.answer == GROUNDED
    assert len(await rig.h.store.list_records()) == 2


# --- prompt versions --------------------------------------------------------------------


async def linked_prompt(prompts: PromptServer, text: str) -> tuple[Any, Any]:
    """Ask a question with this system prompt; the prompt that its first call is linked to."""
    exporter = InMemorySpanExporter()
    with tracing(exporter=exporter, prompts=prompts) as traces:
        rig = make_assistant(
            {PRIMARY: list(SCRIPT)},
            config=assistant_config(system_prompt=text),
            observers=[traces],
        )
        traces.link_prompt(rig.service.config.prompt, rig.service.config.system_prompt)
        await ask_assistant(rig)
        _, call, _ = sent(traces, exporter)
    # The version that is computed from the text is there in any case.
    assert call.attributes["langfuse.version"] == rig.service.config.prompt_version
    return shown(call, "observation.prompt.name"), shown(call, "observation.prompt.version")


def publish(prompts: PromptServer, text: str) -> tuple[int, str]:
    with tracing(prompts=prompts) as traces:
        return publish_prompt(traces.client, assistant_config(system_prompt=text).prompt, text)


async def test_ob09_a_published_prompt_is_linked_to_the_calls_that_use_it() -> None:
    prompts = PromptServer()
    assert publish(prompts, "First prompt.") == (1, "copied")
    assert publish(prompts, "Second prompt.") == (2, "copied")

    # Each text finds its own version, whichever of them is in production.
    assert await linked_prompt(prompts, "First prompt.") == ("assistant-system", 1)
    assert await linked_prompt(prompts, "Second prompt.") == ("assistant-system", 2)


async def test_ob09_a_prompt_that_was_not_published_is_not_linked(
    caplog: pytest.LogCaptureFixture,
) -> None:
    prompts = PromptServer()
    publish(prompts, "First prompt.")

    with caplog.at_level(logging.WARNING, logger="tacticlens_ai.observability"):
        assert await linked_prompt(prompts, "A change nobody published.") == (None, None)

    assert "push_prompt.py" in caplog.text


async def test_ob09_a_prompt_that_was_edited_in_langfuse_is_not_linked() -> None:
    prompts = PromptServer()
    publish(prompts, "First prompt.")
    prompts.versions[0]["prompt"] = "Something else under the same label."

    assert await linked_prompt(prompts, "First prompt.") == (None, None)


async def test_ob07_without_the_prompt_service_the_calls_are_traced_all_the_same() -> None:
    prompts = PromptServer()
    prompts.down = True

    assert await linked_prompt(prompts, "First prompt.") == (None, None)


def test_ob09_publishing_the_same_text_again_makes_no_new_version() -> None:
    prompts = PromptServer()

    assert publish(prompts, "First prompt.") == (1, "copied")
    assert publish(prompts, "First prompt.") == (1, "nothing to do")

    (version,) = prompts.versions
    text_version = assistant_config(system_prompt="First prompt.").prompt_version
    assert version["labels"] == [f"text-{text_version}", "production"]


def test_ob09_a_prompt_that_comes_back_is_the_one_in_production_again() -> None:
    # The second prompt did worse in the evaluation, and its change was taken back.
    prompts = PromptServer()
    publish(prompts, "First prompt.")
    publish(prompts, "Second prompt.")

    assert publish(prompts, "First prompt.") == (1, "in production again")

    first, second = prompts.versions
    assert "production" in first["labels"]
    assert "production" not in second["labels"]
    # Both keep the label that links their traces.
    assert [len(version["labels"]) for version in prompts.versions] == [2, 1]


def test_ob09_a_look_up_that_is_repeated_does_not_repeat_its_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    prompts = PromptServer()
    config = assistant_config(system_prompt="First prompt.")
    with tracing(prompts=prompts) as traces, caplog.at_level(logging.INFO, "tacticlens_ai"):
        for _ in range(3):
            assert traces.link_prompt(config.prompt, config.system_prompt) is False
        assert len(caplog.records) == 1
        prompts.down = True  # another reason is worth another line
        assert traces.link_prompt(config.prompt, config.system_prompt) is False
        assert len(caplog.records) == 2

        prompts.down = False
        publish(prompts, "First prompt.")
        assert traces.link_prompt(config.prompt, config.system_prompt) is True


def test_ob09_a_failure_while_publishing_is_not_taken_for_a_missing_prompt() -> None:
    prompts = PromptServer()
    prompts.down = True

    with pytest.raises(Exception, match="403"):
        publish(prompts, "First prompt.")

    assert [request.method for request in prompts.requests] == ["GET"]


# --- keys -------------------------------------------------------------------------------


BOTH = ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")


def test_ob01_without_keys_there_is_no_tracing(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        assert build_tracing(keys(**dict.fromkeys(BOTH, " "))) is None

    # Not a warning at every start: the keys are optional.
    assert [r.levelname for r in caplog.records if r.levelno > logging.INFO] == []


@pytest.mark.parametrize("missing", BOTH)
def test_ob01_one_key_alone_is_a_mistake_that_is_named(
    missing: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        assert build_tracing(keys(**{missing: ""})) is None

    assert missing in caplog.text
    assert SECRET not in caplog.text


async def test_ob01_region_and_environment_are_the_ones_of_the_settings() -> None:
    exporter, prompts = InMemorySpanExporter(), PromptServer()
    changes = {
        "LANGFUSE_BASE_URL": "https://us.cloud.langfuse.com",
        "LANGFUSE_TRACING_ENVIRONMENT": "production",
    }
    with tracing(exporter=exporter, prompts=prompts, **changes) as traces:
        rig = make_assistant({PRIMARY: list(SCRIPT)}, observers=[traces])
        traces.link_prompt(rig.service.config.prompt, rig.service.config.system_prompt)
        await ask_assistant(rig)
        spans = sent(traces, exporter)

    assert [request.url.host for request in prompts.requests] == ["us.cloud.langfuse.com"]
    assert {span.attributes["langfuse.environment"] for span in spans} == {"production"}


@pytest.mark.parametrize(
    "name", ["Production", "TacticLens demo", "langfuse-test", "a.b", "a" * 41]
)
def test_an_environment_that_langfuse_does_not_accept_stops_the_start(name: str) -> None:
    with pytest.raises(ValidationError, match="LANGFUSE_TRACING_ENVIRONMENT"):
        keys(LANGFUSE_TRACING_ENVIRONMENT=name)


def test_the_client_does_not_become_the_tracer_of_the_whole_process() -> None:
    from opentelemetry import trace

    before = trace.get_tracer_provider()
    with tracing():
        assert trace.get_tracer_provider() is before
