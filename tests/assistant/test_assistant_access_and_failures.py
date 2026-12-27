"""Who may ask, and what happens when a model, the quota or the metrics provider fails.

Scenarios AS-11, AS-13, AS-16, AS-17, AS-18 and AS-19.
"""

import asyncio
import logging

import pytest

from support.assistant_factory import (
    OWN_METRICS,
    OWN_SHOTS,
    QUESTION,
    SYSTEM_PROMPT,
    ask,
    asks_for,
    assistant_config,
    make_assistant,
    rows,
    says,
)
from support.fake_llm import CHEAP, LOCAL, PRIMARY, Fail
from support.gateway_factory import ONE_REQUEST, config_data, in_flight
from support.metrics import ANALYST, COACH, OUTSIDER, PLAYER, TEAM, Slow, SpyProvider
from tacticlens_ai.assistant import Forbidden, UngroundedAnswer
from tacticlens_ai.auth import AuthContext, Membership
from tacticlens_ai.gateway import AllModelsFailed, InputTooLarge, ProviderRejected, QuotaExceeded
from tacticlens_ai.tools import MetricsUnavailable

GROUNDED = "Kartal SK pressed intensively: a PPDA of 9.8 with 54.3 % possession."
ANSWERS = [asks_for(OWN_METRICS), says(GROUNDED)]


def nothing_was_called(rig) -> bool:
    return rig.client.calls == [] and rig.provider.called("team_metrics") == []


# --- AS-13 and AS-11: who may ask about which match -----------------------------------


@pytest.mark.parametrize("ctx", [COACH, ANALYST])
async def test_as13_a_coach_and_an_analyst_of_the_team_may_ask(ctx: AuthContext) -> None:
    rig = make_assistant({PRIMARY: list(ANSWERS)})

    answer = await ask(rig, ctx=ctx)

    assert answer.status == "answered"
    assert {r.user_id for r in await rows(rig)} == {ctx.user_id}


@pytest.mark.parametrize(
    "ctx",
    [
        PLAYER,  # a member with the read-only role
        OUTSIDER,  # a coach, but of another team
        AuthContext(user_id="u-07"),  # no team at all
        AuthContext(user_id="u-08", is_admin=True),  # UC-11 does not name the administrator
        AuthContext(user_id="u-10", memberships=(Membership(team_id=TEAM, role="Coach"),)),
        AuthContext(user_id="u-11", memberships=(Membership(team_id=TEAM, role="admin"),)),
    ],
)
async def test_as13_nobody_else_may_ask_and_nothing_is_called_for_them(ctx: AuthContext) -> None:
    rig = make_assistant({PRIMARY: list(ANSWERS)})

    with pytest.raises(Forbidden):
        await ask(rig, ctx=ctx)

    assert nothing_was_called(rig)
    assert rig.provider.calls == []  # not even the question whether the match exists
    assert await rows(rig) == []


async def test_as13_the_role_counts_for_the_team_of_the_request_only() -> None:
    both = AuthContext(
        user_id="u-05",
        memberships=(
            Membership(team_id="t-02", role="coach"),
            Membership(team_id=TEAM, role="player"),
        ),
    )
    rig = make_assistant({PRIMARY: list(ANSWERS)})

    with pytest.raises(Forbidden):
        await ask(rig, ctx=both)

    assert nothing_was_called(rig)


async def test_as13_the_roles_that_may_ask_are_a_configuration_value() -> None:
    rig = make_assistant(
        {PRIMARY: list(ANSWERS)}, config=assistant_config(allowed_roles=("coach",))
    )

    with pytest.raises(Forbidden):
        await ask(rig, ctx=ANALYST)

    assert nothing_was_called(rig)


async def test_as11_a_match_outside_the_library_of_the_team_is_refused_before_any_model() -> None:
    rig = make_assistant({PRIMARY: list(ANSWERS)}, provider=SpyProvider(access=False))

    with pytest.raises(Forbidden) as refused:
        await ask(rig, match_id="m-900")

    assert rig.provider.calls == [("check_access", ("m-900", TEAM), COACH)]
    assert nothing_was_called(rig)
    assert await rows(rig) == []
    assert await in_flight(rig.h) == 0
    assert "m-900" not in str(refused.value)


async def test_as11_the_refusal_does_not_say_whether_the_match_exists() -> None:
    # The same exception text for a match of another team and for a match nobody has.
    texts = set()
    for match_id in ("m-900", "m-404"):
        rig = make_assistant(provider=SpyProvider(access=False))
        with pytest.raises(Forbidden) as refused:
            await ask(rig, match_id=match_id)
        texts.add(str(refused.value))

    assert len(texts) == 1


async def test_as11_the_three_refusals_say_which_rule_applied() -> None:
    not_member = make_assistant()
    wrong_role = make_assistant()
    no_match = make_assistant(provider=SpyProvider(access=False))

    with pytest.raises(Forbidden) as first:
        await ask(not_member, ctx=OUTSIDER)
    with pytest.raises(Forbidden) as second:
        await ask(wrong_role, ctx=PLAYER)
    with pytest.raises(Forbidden) as third:
        await ask(no_match)

    assert len({str(first.value), str(second.value), str(third.value)}) == 3
    assert {first.value.code, second.value.code, third.value.code} == {"forbidden"}


async def test_as11_a_question_that_is_too_long_is_refused_before_anything_is_called() -> None:
    rig = make_assistant(config=assistant_config(max_question_chars=50))

    with pytest.raises(InputTooLarge) as refused:
        await ask(rig, "x" * 51)

    assert (refused.value.limit_chars, refused.value.actual_chars) == (50, 51)
    assert rig.provider.calls == []
    assert rig.client.calls == []


async def test_as11_a_question_of_exactly_the_allowed_length_is_answered() -> None:
    rig = make_assistant({PRIMARY: list(ANSWERS)}, config=assistant_config(max_question_chars=50))

    answer = await ask(rig, "x" * 50)

    assert answer.status == "answered"


# --- AS-18: quota ---------------------------------------------------------------------


async def test_as18_a_team_without_quota_left_gets_no_model_call_and_no_tool() -> None:
    rig = make_assistant({PRIMARY: list(ANSWERS)})
    await rig.h.store.set_quota(TEAM, ONE_REQUEST - 1, updated_by="test")

    with pytest.raises(QuotaExceeded):
        await ask(rig)

    assert nothing_was_called(rig)


@pytest.mark.parametrize("ctx", [OUTSIDER, PLAYER])
async def test_as18_a_user_who_may_not_ask_is_not_told_about_the_quota(ctx: AuthContext) -> None:
    rig = make_assistant()
    await rig.h.store.set_quota(TEAM, ONE_REQUEST - 1, updated_by="test")

    with pytest.raises(Forbidden) as refused:
        await ask(rig, ctx=ctx)

    assert "quota" not in str(refused.value)


async def test_as18_the_quota_is_held_for_the_model_that_the_caller_names() -> None:
    held: list[int] = []

    class Watching(SpyProvider):
        async def team_metrics(self, args, ctx):
            held.append(await in_flight(rig.h))
            return await super().team_metrics(args, ctx)

    rig = make_assistant({CHEAP: list(ANSWERS)}, provider=Watching())

    await ask(rig, model="cheap", purpose="evaluation")

    async with rig.h.gateway.admission(team_id=TEAM, purpose="evaluation", model="cheap"):
        assert held == [await in_flight(rig.h)]
    assert held != [ONE_REQUEST]  # what the configured model would need


async def test_as18_the_library_is_checked_before_the_quota() -> None:
    rig = make_assistant(provider=SpyProvider(access=False))
    await rig.h.store.set_quota(TEAM, ONE_REQUEST - 1, updated_by="test")

    with pytest.raises(Forbidden):
        await ask(rig)


async def test_as18_one_question_holds_one_share_of_the_quota_for_all_its_calls() -> None:
    held: list[int] = []

    class Watching(SpyProvider):
        async def team_metrics(self, args, ctx):
            held.append(await in_flight(rig.h))
            return await super().team_metrics(args, ctx)

    rig = make_assistant({PRIMARY: list(ANSWERS)}, provider=Watching())

    await ask(rig)

    assert held == [ONE_REQUEST]
    assert await in_flight(rig.h) == 0


# --- AS-16: Claude does not answer ----------------------------------------------------


async def test_as16_the_question_starts_again_on_the_local_model() -> None:
    rig = make_assistant({PRIMARY: Fail("timeout"), LOCAL: list(ANSWERS)})

    answer = await ask(rig)

    assert answer.status == "answered"
    assert answer.fallback_used is True
    assert answer.model == "llama3.1:8b"
    assert answer.answer == GROUNDED
    first_local = rig.calls(LOCAL)[0]
    assert first_local.messages == [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": QUESTION},
    ]
    assert first_local.tools == rig.calls(PRIMARY)[0].tools


async def test_as16_a_failure_in_the_middle_starts_the_whole_question_again() -> None:
    # The local model never continues a conversation that Claude began: it gets the
    # question from the start and calls the tools itself.
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), Fail("timeout")], LOCAL: list(ANSWERS)})

    answer = await ask(rig)

    assert answer.fallback_used is True
    assert [len(call.messages) for call in rig.calls(LOCAL)] == [2, 4]
    assert len(rig.provider.called("team_metrics")) == 2


async def test_as16_the_tools_of_the_first_conversation_are_no_source_of_the_second() -> None:
    local = [asks_for(OWN_SHOTS), says("14 shots.")]
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), Fail("timeout")], LOCAL: local})

    answer = await ask(rig)

    assert answer.used_tools == ["shots"]
    assert [stat.id for stat in answer.used_stats] == ["shots"]


async def test_as16_a_value_only_claude_was_given_does_not_support_the_local_answer() -> None:
    local = [asks_for(OWN_SHOTS), says("A PPDA of 9.8."), says("A PPDA of 9.8.")]
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), Fail("timeout")], LOCAL: local})

    with pytest.raises(UngroundedAnswer):
        await ask(rig)


async def test_as16_both_attempts_are_one_request_under_one_share_of_the_quota() -> None:
    rig = make_assistant({PRIMARY: Fail("timeout"), LOCAL: list(ANSWERS)})

    answer = await ask(rig)

    recorded = await rows(rig)
    assert {r.request_id for r in recorded} == {answer.request_id}
    assert [(r.model, r.status) for r in recorded] == [
        (PRIMARY, "timeout"),
        (LOCAL, "ok"),
        (LOCAL, "ok"),
    ]
    assert [r.attempt_no for r in recorded] == [1, 2, 3]
    assert await in_flight(rig.h) == 0


async def test_as16_when_the_local_model_fails_too_there_is_no_answer() -> None:
    for kind in ("connection", "not_found", "bad_request"):
        rig = make_assistant({PRIMARY: Fail("timeout"), LOCAL: Fail(kind)})

        with pytest.raises(AllModelsFailed) as failed:
            await ask(rig)

        # Both models are named for the log. A local model that refuses the request is one
        # more failed model: the cause is the outage of Claude, and trying again can help.
        assert failed.value.failures == ((PRIMARY, "timeout"), (LOCAL, kind))
        assert await in_flight(rig.h) == 0


async def test_as16_a_request_that_the_provider_rejects_is_not_sent_to_the_local_model() -> None:
    rig = make_assistant({PRIMARY: Fail("bad_request"), LOCAL: list(ANSWERS)})

    with pytest.raises(ProviderRejected):
        await ask(rig)

    assert rig.calls(LOCAL) == []


async def test_as16_an_unsupported_answer_is_not_a_reason_to_ask_the_local_model() -> None:
    rig = make_assistant(
        {
            PRIMARY: [asks_for(OWN_METRICS), says("PPDA 7.5."), says("PPDA 8.")],
            LOCAL: list(ANSWERS),
        }
    )

    with pytest.raises(UngroundedAnswer):
        await ask(rig)

    assert rig.calls(LOCAL) == []


async def test_as16_an_evaluation_question_is_not_started_again() -> None:
    rig = make_assistant({PRIMARY: Fail("timeout"), LOCAL: list(ANSWERS)})

    with pytest.raises(AllModelsFailed):
        await ask(rig, purpose="evaluation")

    assert rig.calls(LOCAL) == []
    assert {r.purpose for r in await rows(rig)} == {"evaluation"}


async def test_as16_the_caller_can_name_another_model_for_a_question() -> None:
    rig = make_assistant({CHEAP: list(ANSWERS)})

    answer = await ask(rig, model="cheap", purpose="evaluation")

    assert answer.model == "claude-haiku-5-5"
    assert rig.calls(PRIMARY) == []
    assert {r.model for r in await rows(rig)} == {CHEAP}


async def test_as16_without_a_configured_local_model_the_failure_is_final() -> None:
    gateway_config = config_data()
    del gateway_config["models"]["primary"]["fallback"]
    rig = make_assistant(
        {PRIMARY: Fail("timeout"), LOCAL: list(ANSWERS)}, gateway_config=gateway_config
    )

    with pytest.raises(AllModelsFailed):
        await ask(rig)

    assert rig.calls(LOCAL) == []


async def test_as16_the_restart_is_announced_as_an_event() -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), Fail("timeout")], LOCAL: list(ANSWERS)})

    events = [
        event
        async for event in rig.service.events(
            question=QUESTION, match_id="m-001", team_id=TEAM, ctx=COACH
        )
    ]

    assert [event.type for event in events] == ["tool", "fallback", "tool", "answer"]
    assert events[-1].answer.fallback_used is True


async def test_as16_the_gateway_never_switches_models_inside_a_conversation() -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), Fail("timeout")], LOCAL: says("x")})

    await ask(rig)

    # Every call to the local model that exists is a restart with two messages; none
    # carries the four messages of the conversation that Claude began.
    assert all(len(call.messages) == 2 for call in rig.calls(LOCAL))


async def test_as16_the_local_model_has_its_own_three_calls() -> None:
    rig = make_assistant(
        {
            PRIMARY: [asks_for(OWN_METRICS), asks_for(OWN_METRICS), Fail("timeout")],
            LOCAL: asks_for(OWN_METRICS),
        }
    )

    answer = await ask(rig)

    assert len(rig.calls(PRIMARY)) == 3
    assert len(rig.calls(LOCAL)) == 3
    assert answer.status == "refused"
    assert answer.fallback_used is True


# --- AS-17: the metrics provider fails ------------------------------------------------


@pytest.mark.parametrize("where", ["access", "team_metrics_result"])
async def test_as17_the_text_of_a_provider_error_is_not_logged(
    caplog: pytest.LogCaptureFixture, where: str
) -> None:
    caplog.set_level(logging.DEBUG)
    failing = SpyProvider(**{where: RuntimeError("database is gone: password=hunter2")})

    with pytest.raises(MetricsUnavailable) as failure:
        await ask(make_assistant({PRIMARY: list(ANSWERS)}, provider=failing))

    assert "hunter2" not in str(failure.value)
    assert any("RuntimeError" in record.getMessage() for record in caplog.records)
    assert "hunter2" not in caplog.text
    assert not any("hunter2" in repr(record.__dict__) for record in caplog.records)


async def test_as17_a_failing_tool_ends_the_question_without_an_answer() -> None:
    provider = SpyProvider(team_metrics_result=RuntimeError("database is gone"))
    rig = make_assistant({PRIMARY: list(ANSWERS)}, provider=provider)

    with pytest.raises(MetricsUnavailable):
        await ask(rig)

    assert len(rig.calls()) == 1  # the model is not asked again
    assert await in_flight(rig.h) == 0


async def test_as17_a_tool_that_does_not_answer_in_time_ends_the_question() -> None:
    provider = SpyProvider(team_metrics_result=Slow(5.0))
    rig = make_assistant(
        {PRIMARY: list(ANSWERS)},
        provider=provider,
        config=assistant_config(tool_timeout_seconds=0.05),
    )

    with pytest.raises(MetricsUnavailable):
        await ask(rig)

    assert provider.running == 0  # the call that hung was cancelled
    assert len(rig.calls()) == 1


async def test_as17_a_failing_access_check_is_not_read_as_no_access() -> None:
    rig = make_assistant(provider=SpyProvider(access=RuntimeError("database is gone")))

    with pytest.raises(MetricsUnavailable):
        await ask(rig)

    assert rig.client.calls == []


async def test_as17_an_access_check_that_does_not_answer_in_time_ends_the_question() -> None:
    rig = make_assistant(
        provider=SpyProvider(access=Slow(5.0, True)),
        config=assistant_config(tool_timeout_seconds=0.05),
    )

    with pytest.raises(MetricsUnavailable):
        await ask(rig)

    assert rig.client.calls == []


async def test_as17_an_access_answer_that_is_not_true_or_false_is_a_failure() -> None:
    rig = make_assistant(provider=SpyProvider(access="yes"))

    with pytest.raises(MetricsUnavailable):
        await ask(rig)

    assert rig.client.calls == []


async def test_as17_a_provider_that_cancels_itself_has_failed() -> None:
    # For example a query shared by two requests, stopped when the other request went away.
    in_a_tool = make_assistant(
        {PRIMARY: list(ANSWERS)},
        provider=SpyProvider(team_metrics_result=asyncio.CancelledError()),
    )
    in_the_access_check = make_assistant(provider=SpyProvider(access=asyncio.CancelledError()))

    for rig in (in_a_tool, in_the_access_check):
        with pytest.raises(MetricsUnavailable):
            await ask(rig)
        assert await in_flight(rig.h) == 0


@pytest.mark.parametrize("where", ["access", "team_metrics_result"])
async def test_as17_a_question_that_is_cancelled_stays_cancelled(where: str) -> None:
    provider = SpyProvider(**{where: Slow(5.0)})
    rig = make_assistant({PRIMARY: list(ANSWERS)}, provider=provider)
    question = asyncio.create_task(ask(rig))
    await provider.waiting.wait()

    question.cancel()

    with pytest.raises(asyncio.CancelledError):
        await question
    assert provider.running == 0
    assert await in_flight(rig.h) == 0


# --- AS-19: log content ---------------------------------------------------------------

CLOCK = {"created", "msecs", "relativeCreated", "thread", "process", "taskName"}
MARKED_QUESTION = "zq-question-marker: how did Emre play?"
MARKED_ANSWER = "zq-answer-marker: a PPDA of 9.8."  # no digit of its own: it has to pass the check


async def test_as19_one_record_describes_the_question(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says(MARKED_ANSWER)]})

    answer = await ask(rig, MARKED_QUESTION)

    (record,) = [r for r in caplog.records if r.name == "tacticlens_ai.assistant"]
    assert record.levelno == logging.INFO
    assert record.request_id == answer.request_id
    assert (record.team_id, record.user_id, record.match_id) == (TEAM, "u-01", "m-001")
    assert (record.status, record.model, record.fallback_used) == (
        "answered",
        "claude-sonnet-5-6",
        False,
    )
    assert record.tools == ["team_metrics"]
    assert record.model_calls == 2
    assert record.prompt_version == rig.service.config.prompt_version


async def test_as19_no_log_record_holds_the_question_the_answer_or_a_tool_result(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS), says("zq-first-marker: PPDA 7.5."), says(MARKED_ANSWER)]}
    )

    await ask(rig, MARKED_QUESTION)

    assert caplog.records
    for record in caplog.records:
        # Without the clock fields of a record: a time stamp can hold any digits.
        fields = {key: value for key, value in record.__dict__.items() if key not in CLOCK}
        text = record.getMessage() + repr(fields)
        assert "zq-" not in text
        assert "Kartal SK" not in text  # content of a tool result
        assert "7.5" not in text  # the unsupported number of the first answer


async def test_as19_a_question_without_an_answer_is_logged_with_its_reason(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says("PPDA 7.5."), says("PPDA 8.")]})

    with pytest.raises(UngroundedAnswer):
        await ask(rig)

    (record,) = [r for r in caplog.records if r.name == "tacticlens_ai.assistant"]
    assert record.levelno == logging.WARNING
    assert record.status == "ungrounded_answer"
    assert record.ungrounded_numbers == 1


def record_of(caplog: pytest.LogCaptureFixture) -> logging.LogRecord:
    """The one record of the question; others of the same logger describe a single step."""
    (record,) = [r for r in caplog.records if hasattr(r, "model_calls")]
    return record


@pytest.mark.parametrize(
    ("status", "failing"),
    [
        ("forbidden", {"provider": SpyProvider(access=False)}),
        ("metrics_unavailable", {"provider": SpyProvider(access=RuntimeError("gone"))}),
        ("input_too_large", {"config": assistant_config(max_question_chars=5)}),
        ("provider_rejected", {"script": {PRIMARY: Fail("bad_request")}}),
        ("all_models_failed", {"script": {PRIMARY: Fail("timeout"), LOCAL: Fail("timeout")}}),
    ],
)
async def test_as19_every_failed_question_leaves_one_record(
    caplog: pytest.LogCaptureFixture, status: str, failing: dict
) -> None:
    caplog.set_level(logging.INFO)
    options = dict(failing)
    rig = make_assistant(options.pop("script", None), **options)

    with pytest.raises(Exception) as failure:  # noqa: PT011 - the kind is checked by its code
        await ask(rig)

    assert failure.value.code == status
    assert (record_of(caplog).status, record_of(caplog).levelno) == (status, logging.WARNING)


async def test_as19_a_question_without_quota_leaves_one_record(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    rig = make_assistant()
    await rig.h.store.set_quota(TEAM, ONE_REQUEST - 1, updated_by="test")

    with pytest.raises(QuotaExceeded):
        await ask(rig)

    assert record_of(caplog).status == "quota_exceeded"
    assert record_of(caplog).model_calls == 0


async def test_as19_an_answer_of_the_local_model_is_logged_as_such(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    rig = make_assistant({PRIMARY: Fail("timeout"), LOCAL: list(ANSWERS)})

    await ask(rig)

    record = record_of(caplog)
    assert (record.status, record.model) == ("answered", "llama3.1:8b")
    assert record.fallback_used is True


async def test_as19_a_failed_question_names_the_model_that_was_called_last(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS), Fail("timeout")], LOCAL: Fail("connection")}
    )

    with pytest.raises(AllModelsFailed):
        await ask(rig)

    record = record_of(caplog)
    assert (record.status, record.model) == ("all_models_failed", "llama3.1:8b")
    assert record.fallback_used is True
    assert record.model_calls == 3  # two on Claude, one on the local model
    assert record.tools == ["team_metrics"]


async def test_as19_the_record_of_a_fixed_reply_names_the_tools_that_ran(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    rig = make_assistant({PRIMARY: asks_for(OWN_METRICS)})  # it never stops asking

    answer = await ask(rig)

    assert answer.used_tools == []  # the reply is based on nothing
    assert record_of(caplog).status == "refused"
    assert record_of(caplog).tools == ["team_metrics"]


async def test_as19_a_cancelled_question_leaves_a_record(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    provider = SpyProvider(team_metrics_result=Slow(5.0))
    rig = make_assistant({PRIMARY: list(ANSWERS)}, provider=provider)
    question = asyncio.create_task(ask(rig))
    await provider.waiting.wait()

    question.cancel()
    with pytest.raises(asyncio.CancelledError):
        await question

    record = record_of(caplog)
    assert (record.status, record.levelno) == ("cancelled", logging.WARNING)
    assert record.model_calls == 1  # it was paid


async def test_as19_an_unexpected_failure_leaves_a_record(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.INFO)
    rig = make_assistant({PRIMARY: list(ANSWERS)})

    def broken(*_: object) -> None:
        raise ZeroDivisionError("zq-detail")

    monkeypatch.setattr("tacticlens_ai.assistant.service.check_grounding", broken)
    with pytest.raises(ZeroDivisionError):
        await ask(rig)

    record = record_of(caplog)
    assert (record.status, record.model_calls) == ("internal_error", 2)
    assert "zq-detail" not in record.getMessage()


async def test_as19_a_reader_who_stops_after_the_answer_leaves_one_record(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    rig = make_assistant({PRIMARY: list(ANSWERS)})
    events = rig.service.events(question=QUESTION, match_id="m-001", team_id=TEAM, ctx=COACH)

    async for event in events:
        if event.type == "answer":
            break
    await events.aclose()

    assert record_of(caplog).status == "answered"
