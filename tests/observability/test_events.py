"""What the gateway and the assistant tell the monitoring, and that it cannot hurt them."""

import asyncio
import logging

import pytest

from support.assistant_factory import OWN_METRICS, asks_for, make_assistant, rows, says
from support.assistant_factory import ask as ask_assistant
from support.fake_llm import LOCAL, PRIMARY, Fail, Hang, Reply, Stream
from support.gateway_factory import ONE_REQUEST, ask, config_data, make_gateway
from support.metrics import PLAYER
from support.observers import NAMES, Broken, Recorder
from tacticlens_ai.assistant.errors import RoleNotAllowed, UngroundedAnswer
from tacticlens_ai.gateway import AllModelsFailed, QuotaExceeded
from tacticlens_ai.observability.events import Observer, PromptRef
from tacticlens_ai.usage import UsageRecord

GROUNDED = "Kartal SK pressed intensively: a PPDA of 9.8 with 54.3 % possession."
PROMPT = PromptRef(name="assistant-system", version="abc123")


async def test_ob03_a_call_is_reported_when_it_starts_and_when_it_ends() -> None:
    seen = Recorder()
    h = make_gateway({PRIMARY: Reply(text="answer")}, observers=[seen])

    result = await h.gateway.complete(ask(prompt=PROMPT))

    assert seen.names() == ["call_started", "call_finished"]
    (started,), (finished,) = seen.of("call_started"), seen.of("call_finished")
    assert (started.request_id, started.attempt_no) == (result.request_id, 1)
    assert (started.model, started.purpose, started.prompt) == (PRIMARY, "assistant", PROMPT)
    assert started.messages == ask().messages
    (stored,) = await h.store.list_records()
    assert finished.record == stored
    assert finished.record.attempt_id == started.attempt_id
    assert finished.output == result.message


async def test_ob03_every_attempt_of_a_request_is_reported() -> None:
    seen = Recorder()
    h = make_gateway(
        {PRIMARY: [Fail("rate_limited"), Fail("timeout")], LOCAL: Reply()}, observers=[seen]
    )

    await h.gateway.complete(ask())

    assert seen.names() == ["call_started", "call_finished"] * 3
    records: list[UsageRecord] = [event.record for event in seen.of("call_finished")]
    assert [(r.model, r.status, r.error_kind) for r in records] == [
        (PRIMARY, "provider_error", "rate_limited"),
        (PRIMARY, "timeout", "timeout"),
        (LOCAL, "ok", None),
    ]
    assert [event.output for event in seen.of("call_finished")][:2] == [None, None]


async def test_ob03_a_call_that_nobody_waits_for_any_more_is_reported_too() -> None:
    seen = Recorder()
    h = make_gateway({PRIMARY: Hang()}, observers=[seen])

    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.02):
            await h.gateway.complete(ask())

    assert [e.record.status for e in seen.of("call_finished")] == ["interrupted"]


async def test_ob03_a_stream_that_breaks_is_reported() -> None:
    seen = Recorder()
    h = make_gateway({PRIMARY: Stream(("half",), then=Fail("connection"))}, observers=[seen])

    _ = [event async for event in h.gateway.stream(ask())]

    assert [e.record.status for e in seen.of("call_finished")] == ["interrupted"]


async def test_ob03_a_refused_request_is_reported_with_the_limit_that_refused_it() -> None:
    seen = Recorder()
    h = make_gateway(observers=[seen])
    await h.store.set_quota("t-01", ONE_REQUEST - 1, "admin")

    with pytest.raises(QuotaExceeded):
        await h.gateway.complete(ask())

    assert seen.names() == ["quota_refused"]
    (refused,) = seen.of("quota_refused")
    assert (refused.purpose, refused.scope) == ("assistant", "team")


async def test_ob03_a_usage_record_that_cannot_be_written_is_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = Recorder()
    h = make_gateway(observers=[seen])

    async def fail(row: UsageRecord) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(h.store, "record", fail)

    await h.gateway.complete(ask())

    assert seen.names() == ["call_started", "call_finished", "usage_not_stored"]


async def test_ob03_the_month_is_read_from_the_usage_records() -> None:
    h = make_gateway()
    await h.gateway.complete(ask())

    budget = await h.gateway.month_budget()

    assert (budget.month, budget.spent_micro_usd) == ("2026-12", ONE_REQUEST)
    assert budget.limit_micro_usd == 100_000_000


async def test_ob03_a_question_is_reported_with_its_outcome() -> None:
    seen = Recorder()
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says(GROUNDED)]}, observers=[seen])

    answer = await ask_assistant(rig)

    assert seen.names() == [
        "question_started",
        *["call_started", "call_finished"] * 2,
        "question_finished",
    ]
    (started,), (finished,) = seen.of("question_started"), seen.of("question_finished")
    prompt = PromptRef(name="assistant-system", version=rig.service.config.prompt_version)
    assert started.request_id == finished.request_id == answer.request_id
    assert started.prompt == prompt
    # Every model call names the prompt it was made with (FR-38).
    assert [event.prompt for event in seen.of("call_started")] == [prompt, prompt]
    assert (finished.status, finished.answer, finished.purpose) == (
        "answered",
        GROUNDED,
        "assistant",
    )
    assert (finished.fallback_used, finished.model_calls) == (False, 2)
    assert 0 <= finished.seconds < 5


async def test_ob03_a_question_without_an_answer_is_reported_with_its_reason() -> None:
    seen = Recorder()
    wrong = says("A PPDA of 7.7.")
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), wrong, wrong]}, observers=[seen])

    with pytest.raises(UngroundedAnswer):
        await ask_assistant(rig)
    with pytest.raises(RoleNotAllowed):
        await ask_assistant(rig, ctx=PLAYER)

    first, second = seen.of("question_finished")
    assert (first.status, first.answer) == ("ungrounded_answer", None)
    # Refused before any model call: nothing was started.
    assert (second.status, second.request_id) == ("forbidden", None)
    assert len(seen.of("question_started")) == 1


async def test_ob03_the_local_model_shows_in_the_outcome() -> None:
    seen = Recorder()
    config = config_data()
    config["models"]["primary"]["max_retries"] = 0
    rig = make_assistant(
        {PRIMARY: Fail("server_error"), LOCAL: Fail("connection")},
        gateway_config=config,
        observers=[seen],
    )

    with pytest.raises(AllModelsFailed):
        await ask_assistant(rig)

    (finished,) = seen.of("question_finished")
    assert (finished.status, finished.fallback_used) == ("all_models_failed", True)


async def test_ob07_a_monitor_that_fails_changes_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken, healthy = Broken(), Recorder()
    script = [asks_for(OWN_METRICS), says(GROUNDED)]
    rig = make_assistant({PRIMARY: list(script)}, observers=[broken, healthy])
    plain = make_assistant({PRIMARY: list(script)})

    with caplog.at_level(logging.WARNING):
        answer = await ask_assistant(rig)

    expected = await ask_assistant(plain)
    assert answer.model_copy(update={"request_id": ""}) == expected.model_copy(
        update={"request_id": ""}
    )
    assert len(await rows(rig)) == len(await rows(plain)) == 2
    # The monitor after the broken one still gets everything.
    assert set(broken.asked) == set(healthy.names())
    # The log names the fault, not the text that was in it.
    assert "RuntimeError" in caplog.text
    assert "secret-text" not in caplog.text


def test_ob07_an_observer_may_ignore_what_it_does_not_need() -> None:
    observer = Observer()
    for name in NAMES:
        assert getattr(observer, name)(None) is None
    assert observer.close() is None
