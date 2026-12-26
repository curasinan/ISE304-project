"""One question, from the first model call to the checked answer.

Scenarios AS-03 to AS-06, AS-09, AS-12 and AS-15.
"""

import json
import logging
from itertools import pairwise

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
    tool_call,
)
from support.fake_llm import LOCAL, PRIMARY, Fail
from support.gateway_factory import ONE_REQUEST, in_flight
from support.metrics import (
    COACH,
    MATCH,
    SHOTS,
    TEAM,
    TEAM_METRICS,
    Slow,
    SpyProvider,
    data,
    nothing,
    stat,
)
from tacticlens_ai.assistant import CANNOT_ANSWER, AssistantAnswer, UngroundedAnswer
from tacticlens_ai.tools.registry import tool_definitions

GROUNDED = "Kartal SK pressed intensively: a PPDA of 9.8 with 54.3 % possession."
PPDA, POSSESSION = TEAM_METRICS.stats[2], TEAM_METRICS.stats[0]


# --- AS-03: a grounded answer ----------------------------------------------------


async def test_as03_an_answer_whose_numbers_come_from_its_tool_results_is_returned() -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says(GROUNDED)]})

    answer = await ask(rig)

    assert answer.answer == GROUNDED
    assert answer.status == "answered"
    assert answer.used_tools == ["team_metrics"]
    assert answer.used_stats == [POSSESSION, PPDA]
    assert answer.model == "claude-sonnet-5-6"
    assert answer.fallback_used is False


async def test_as03_the_first_call_carries_the_system_prompt_the_question_and_the_tools() -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says(GROUNDED)]})

    await ask(rig)

    first = rig.calls()[0]
    assert first.messages == [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": QUESTION},
    ]
    assert first.tools == tool_definitions()


async def test_as03_the_tool_is_run_for_the_match_team_and_user_of_the_request() -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says(GROUNDED)]})

    await ask(rig)

    assert [name for name, _, _ in rig.provider.calls] == ["check_access", "team_metrics"]
    (args,) = rig.provider.called("team_metrics")
    assert (args.match_id, args.team_id, args.team) == (MATCH, TEAM, "own")
    assert all(ctx is COACH for _, _, ctx in rig.provider.calls)


async def test_as03_the_model_gets_its_own_message_back_unchanged_and_then_the_tool_results() -> (
    None
):
    # A provider can want fields of its message back exactly as they were (thinking blocks).
    thinking = [{"type": "thinking", "thinking": "", "signature": "sig-1"}]
    rig = make_assistant(
        {
            PRIMARY: [
                asks_for(OWN_METRICS, OWN_SHOTS, extra=(("thinking_blocks", thinking),)),
                says(GROUNDED),
            ]
        },
        # The first tool is the last to finish; the results keep the order of the calls.
        provider=SpyProvider(team_metrics_result=Slow(0.02, TEAM_METRICS)),
    )

    await ask(rig)

    first, second = rig.calls()
    assert second.messages[:2] == first.messages
    assert second.messages[2] == {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "toolu_team_metrics",
                "type": "function",
                "function": {"name": "team_metrics", "arguments": '{"team": "own"}'},
            },
            {
                "id": "toolu_shots",
                "type": "function",
                "function": {"name": "shots", "arguments": '{"team": "own"}'},
            },
        ],
        "thinking_blocks": thinking,
    }
    results = second.messages[3:]
    assert [(m["role"], m["tool_call_id"]) for m in results] == [
        ("tool", "toolu_team_metrics"),
        ("tool", "toolu_shots"),
    ]
    assert json.loads(results[0]["content"])["stats"][2]["value"] == 9.8
    assert json.loads(results[1]["content"])["stats"][0]["value"] == 14
    assert second.tools == first.tools


async def test_as03_every_call_of_a_conversation_continues_the_one_before() -> None:
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS), says("PPDA 7.5."), says(GROUNDED)]},
    )

    await ask(rig)

    calls = rig.calls()
    assert [len(call.messages) for call in calls] == [2, 4, 6]
    for earlier, later in pairwise(calls):
        assert later.messages[: len(earlier.messages)] == earlier.messages
        assert later.tools == earlier.tools == tool_definitions()


async def test_as03_the_tools_of_one_step_run_at_the_same_time() -> None:
    provider = SpyProvider(
        team_metrics_result=Slow(0.05, TEAM_METRICS), shots_result=Slow(0.05, SHOTS)
    )
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS, OWN_SHOTS), says(GROUNDED)]}, provider=provider
    )

    answer = await ask(rig)

    assert provider.most_running == 2
    assert answer.used_tools == ["team_metrics", "shots"]


async def test_as03_a_second_round_of_tools_is_possible_before_the_answer() -> None:
    rig = make_assistant(
        {
            PRIMARY: [
                asks_for(OWN_METRICS),
                asks_for(OWN_SHOTS),
                says("Kartal SK had 14 shots and a PPDA of 9.8."),
            ]
        }
    )

    answer = await ask(rig)

    assert answer.status == "answered"
    assert answer.used_tools == ["team_metrics", "shots"]
    assert [stat.id for stat in answer.used_stats] == ["ppda", "shots"]
    assert len(rig.calls()[2].messages) == 6  # system, user, and two rounds of call and result


async def test_as03_a_tool_that_was_called_twice_is_listed_once() -> None:
    opponent = tool_call("team_metrics", '{"team": "opponent"}', call_id="toolu_2")
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS, opponent), says(GROUNDED)]})

    answer = await ask(rig)

    assert answer.used_tools == ["team_metrics"]
    assert len(rig.provider.called("team_metrics")) == 2


async def test_as03_every_model_call_of_a_question_is_one_request_in_the_usage_records() -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says(GROUNDED)]})

    answer = await ask(rig)

    recorded = await rows(rig)
    assert [(r.request_id, r.attempt_no) for r in recorded] == [
        (answer.request_id, 1),
        (answer.request_id, 2),
    ]
    assert {(r.team_id, r.user_id, r.purpose, r.status) for r in recorded} == {
        (TEAM, "u-01", "assistant", "ok")
    }
    assert await in_flight(rig.h) == 0  # the share of the quota is given back


async def test_as03_the_answer_is_delivered_as_it_was_checked() -> None:
    # A right-to-left override would show 8.9 where the check read 9.8.
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS), says("  A PPDA of \u202e9.8\u202c\u200b.\n")]}
    )

    answer = await ask(rig)

    assert answer.answer == "A PPDA of 9.8."
    assert answer.status == "answered"


# --- AS-09: the answer schema, and which statistics it lists --------------------------


async def test_as09_the_answer_carries_text_statistics_tools_and_model() -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says(GROUNDED)]})

    answer = await ask(rig)

    assert isinstance(answer, AssistantAnswer)
    body = json.loads(answer.model_dump_json())
    assert set(body) == {
        "request_id",
        "answer",
        "status",
        "used_stats",
        "used_tools",
        "model",
        "fallback_used",
    }
    # FR-25: name, value and match of every statistic the answer is based on.
    assert body["used_stats"][1] == {
        "id": "ppda",
        "name": "PPDA",
        "value": 9.8,
        "unit": "",
        "match_id": MATCH,
        "team": "Kartal SK",
        "player": None,
    }
    assert body["request_id"]


async def test_as09_only_the_statistics_the_answer_states_are_listed() -> None:
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS, OWN_SHOTS), says("Kartal SK took 14 shots.")]}
    )

    answer = await ask(rig)

    assert [(stat.id, stat.value) for stat in answer.used_stats] == [("shots", 14)]
    assert answer.used_tools == ["team_metrics", "shots"]


async def test_as09_two_statistics_with_the_stated_value_are_both_listed() -> None:
    # The check knows values, not meanings: it cannot tell which of the two was meant.
    provider = SpyProvider(shots_result=data(stat("shots", 6), stat("shots_on_target", 6)))
    rig = make_assistant({PRIMARY: [asks_for(OWN_SHOTS), says("6 shots.")]}, provider=provider)

    answer = await ask(rig)

    assert [stat.id for stat in answer.used_stats] == ["shots", "shots_on_target"]


async def test_as09_an_answer_without_numbers_lists_every_statistic_it_was_given() -> None:
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS), says("Kartal SK had more of the ball than not.")]}
    )

    answer = await ask(rig)

    assert answer.status == "answered"
    assert answer.used_stats == list(TEAM_METRICS.stats)


# --- AS-04: a number without a source ---------------------------------------------


async def test_as04_an_answer_with_an_unsupported_number_is_written_again_once() -> None:
    rig = make_assistant(
        {
            PRIMARY: [
                asks_for(OWN_METRICS),
                says("The PPDA was 7.5, about 55 % possession."),
                says(GROUNDED),
            ]
        }
    )

    answer = await ask(rig)

    assert answer.answer == GROUNDED
    assert answer.status == "answered"
    third = rig.calls()[2]
    assert third.messages[-2] == {
        "role": "assistant",
        "content": "The PPDA was 7.5, about 55 % possession.",
    }
    correction = third.messages[-1]
    assert correction["role"] == "user"
    assert "7.5" in correction["content"]
    assert "55" in correction["content"]
    # The way out is to drop the claim, not to write the number in another form.
    assert "words" in correction["content"]
    assert third.messages[:4] == rig.calls()[1].messages  # nothing earlier was changed


async def test_as04_the_second_try_must_not_even_deny_the_number() -> None:
    # Pull request 2, dev-09: "The statistics contain no value of 3.1" is true, was written
    # in both tries, and left the user without an answer.
    denied = "The PPDA was 9.8. I can't confirm the 3.1 you asked for."
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says(denied), says(GROUNDED)]})

    assert (await ask(rig)).answer == GROUNDED

    correction = rig.calls()[2].messages[-1]["content"]
    assert "3.1" in correction
    assert "not even to say that it is wrong" in correction


async def test_as04_a_second_unsupported_answer_ends_the_question_with_an_error() -> None:
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS), says("The PPDA was 7.5."), says("The PPDA was 8.")]}
    )

    with pytest.raises(UngroundedAnswer) as refused:
        await ask(rig)

    assert len(rig.calls()) == 3
    assert "7.5" not in str(refused.value)  # no part of the unsupported answer travels on
    assert "8" not in str(refused.value)
    assert await in_flight(rig.h) == 0


async def test_as04_without_a_call_left_there_is_no_second_try() -> None:
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS), asks_for(OWN_SHOTS), says("The PPDA was 7.5.")]}
    )

    with pytest.raises(UngroundedAnswer):
        await ask(rig)

    assert len(rig.calls()) == 3


async def test_as04_the_tool_results_of_the_question_stay_the_source_after_the_second_try() -> None:
    # The second answer is checked against the same tool results, not against the first answer.
    rig = make_assistant(
        {
            PRIMARY: [
                asks_for(OWN_METRICS),
                says("The PPDA was 7.5."),
                says("As I said, the PPDA was 7.5."),
            ]
        }
    )

    with pytest.raises(UngroundedAnswer):
        await ask(rig)


# --- AS-05: no data -----------------------------------------------------------------


async def test_as05_when_the_tools_have_no_data_the_assistant_says_so() -> None:
    provider = SpyProvider(shots_result=nothing("No shot data for this match."))
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_SHOTS), says("There is no shot data for this match.")]},
        provider=provider,
    )

    answer = await ask(rig, "How many shots did we take?")

    assert answer.status == "no_data"
    assert answer.answer == "There is no shot data for this match."
    assert answer.used_stats == []
    assert answer.used_tools == ["shots"]


async def test_as05_a_number_in_an_answer_without_data_is_not_accepted() -> None:
    provider = SpyProvider(shots_result=nothing("No shot data for this match."))
    rig = make_assistant(
        {
            PRIMARY: [
                asks_for(OWN_SHOTS),
                says("There is no shot data, but a team like yours usually takes 12 shots."),
                says("Probably around 12."),
            ]
        },
        provider=provider,
    )

    with pytest.raises(UngroundedAnswer):
        await ask(rig, "How many shots did we take?")


async def test_as05_data_for_one_part_of_the_question_is_still_an_answer() -> None:
    rig = make_assistant(
        {
            PRIMARY: [
                asks_for(OWN_METRICS, tool_call("player_summary", '{"player": "Nobody"}')),
                says("The PPDA was 9.8. There is no data for that player."),
            ]
        }
    )

    answer = await ask(rig)

    assert answer.status == "answered"
    assert answer.used_stats == [PPDA]
    assert answer.used_tools == ["team_metrics", "player_summary"]


# --- AS-06: the model answers without a tool ----------------------------------------


async def test_as06_text_without_a_tool_call_is_replaced_by_a_fixed_reply() -> None:
    rig = make_assistant({PRIMARY: [says("Your PPDA was probably around 10, as usual.")]})

    answer = await ask(rig)

    assert answer.answer == CANNOT_ANSWER
    assert answer.status == "refused"
    assert answer.used_stats == []
    assert answer.used_tools == []
    assert answer.model == "claude-sonnet-5-6"
    assert len(rig.calls()) == 1
    assert [name for name, _, _ in rig.provider.calls] == ["check_access"]


async def test_as06_a_fixed_reply_states_no_number() -> None:
    assert not any(char.isdigit() for char in CANNOT_ANSWER)
    assert CANNOT_ANSWER.strip()


async def test_as06_a_tool_call_that_was_refused_does_not_count_as_a_tool_result() -> None:
    wrong = tool_call("team_metrics", '{"team": "home"}')
    rig = make_assistant({PRIMARY: [asks_for(wrong), says("You had most of the ball.")]})

    answer = await ask(rig)

    assert answer.status == "refused"
    assert answer.answer == CANNOT_ANSWER
    assert answer.used_tools == []
    assert rig.provider.called("team_metrics") == []
    error = rig.calls()[1].messages[3]
    assert error["role"] == "tool"
    assert set(json.loads(error["content"])) == {"error"}


async def test_as06_the_model_can_correct_a_refused_tool_call() -> None:
    wrong = tool_call("shots", '{"team": "home"}', call_id="toolu_wrong")
    rig = make_assistant({PRIMARY: [asks_for(wrong), asks_for(OWN_METRICS), says(GROUNDED)]})

    answer = await ask(rig)

    assert answer.status == "answered"
    assert answer.used_tools == ["team_metrics"]  # not the call that was refused
    assert len(rig.provider.called("team_metrics")) == 1
    assert rig.provider.called("shots") == []


@pytest.mark.parametrize("question", ["", "  \n", "\u200b", "\u2060 \x00"])
async def test_as15_a_question_without_anything_to_read_calls_nothing(question: str) -> None:
    # The endpoint refuses it with HTTP 422; this is for callers inside the project.
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says(GROUNDED)]})

    with pytest.raises(ValueError, match="empty"):
        await ask(rig, question)

    assert rig.client.calls == []
    assert rig.provider.calls == []


async def test_as03_statistics_that_two_calls_returned_are_listed_once() -> None:
    again = tool_call("team_metrics", '{"team": "own"}', call_id="toolu_again")
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS, again), says("A balanced match.")]})

    answer = await ask(rig)

    assert answer.used_stats == list(TEAM_METRICS.stats)


# --- AS-15: limits ------------------------------------------------------------------


async def test_as15_at_most_three_model_calls_are_made_for_one_question() -> None:
    rig = make_assistant({PRIMARY: asks_for(OWN_METRICS)})  # the model never answers

    answer = await ask(rig)

    assert len(rig.calls()) == 3
    assert rig.calls(LOCAL) == []
    assert answer.status == "refused"
    assert answer.answer == CANNOT_ANSWER
    assert answer.used_stats == []
    assert answer.used_tools == []
    # The tools of the last step are not run: nobody would read their results.
    assert len(rig.provider.called("team_metrics")) == 2
    assert await in_flight(rig.h) == 0


@pytest.mark.parametrize(
    "last",
    [
        says("Kartal SK pressed intensively: a PPDA of 9.8 with 54.3", finish_reason="length"),
        says("", finish_reason="content_filter"),
        says(GROUNDED, finish_reason="content_filter"),
        says(""),
        says("   \n "),
        says(GROUNDED, finish_reason="something_new"),
    ],
)
async def test_as15_an_answer_that_is_cut_off_blocked_or_empty_is_not_shown(last) -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), last]})

    answer = await ask(rig)

    assert answer.status == "refused"
    assert answer.answer == CANNOT_ANSWER
    assert answer.used_stats == []
    assert len(rig.calls()) == 2


async def test_as15_tool_calls_of_a_response_that_was_cut_off_are_not_run() -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS, finish_reason="length")]})

    answer = await ask(rig)

    assert answer.status == "refused"
    assert rig.provider.called("team_metrics") == []
    assert len(rig.calls()) == 1


async def test_as15_more_tool_calls_in_one_step_than_allowed_are_not_run() -> None:
    many = [tool_call("team_metrics", '{"team": "own"}', call_id=f"toolu_{n}") for n in range(5)]
    rig = make_assistant(
        {PRIMARY: [asks_for(*many), says(GROUNDED)]},
        config=assistant_config(max_tool_calls_per_step=3),
    )

    answer = await ask(rig)

    assert len(rig.provider.called("team_metrics")) == 3
    results = rig.calls()[1].messages[3:]
    assert [m["tool_call_id"] for m in results] == [f"toolu_{n}" for n in range(5)]  # one each
    assert ["error" in json.loads(m["content"]) for m in results] == [False] * 3 + [True] * 2
    assert answer.status == "answered"


@pytest.mark.parametrize(
    "arguments",
    [
        '{"team": "ow',
        "team=own",
        '["own"]',
        '"own"',
        "null",
        '{"team": "own"}{}',
        "",
        "  ",
        "[" * 100_000,  # deeper than the JSON reader can go
    ],
    ids=lambda arguments: arguments[:16],
)
async def test_as15_a_tool_call_whose_arguments_are_not_a_json_object_ends_the_question(
    arguments: str,
) -> None:
    # Sent back to the provider, such a call makes the next request fail as a whole.
    broken = tool_call("team_metrics", arguments)
    rig = make_assistant({PRIMARY: [asks_for(OWN_SHOTS, broken), says(GROUNDED)]})

    answer = await ask(rig)

    assert answer.status == "refused"
    assert answer.answer == CANNOT_ANSWER
    assert len(rig.calls()) == 1  # the broken message was not sent back
    assert rig.provider.called("shots") == []  # and no tool of that step was run
    assert rig.provider.called("team_metrics") == []


async def test_as15_a_tool_call_with_an_empty_object_is_a_call_without_arguments() -> None:
    rig = make_assistant(
        {
            PRIMARY: [
                asks_for(tool_call("compare_teams", "{}")),
                says("There is no comparison for this match."),
            ]
        }
    )

    answer = await ask(rig)

    assert answer.status == "no_data"  # the stand-in of the tests has no comparison
    assert answer.used_tools == ["compare_teams"]
    assert len(rig.calls()) == 2


async def test_as15_a_last_call_that_cannot_end_in_an_answer_is_not_made() -> None:
    # Without a tool result nothing the model writes can be shown, and a tool that it asks
    # for on the last call is not run: the call would be paid for the fixed reply.
    refused = tool_call("team_metrics", '{"team": "home"}')
    rig = make_assistant({PRIMARY: [asks_for(refused), asks_for(refused), says(GROUNDED)]})

    answer = await ask(rig)

    assert answer.status == "refused"
    assert len(rig.calls()) == 2


async def test_as15_tool_results_that_fill_the_conversation_end_the_question(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    # The user cannot shorten anything: this is not the HTTP 413 of a question that is too long.
    long_result = data(*[stat(f"s{n}", n, name="x" * 200, team="y" * 80) for n in range(100)])
    calls = [tool_call("team_metrics", '{"team": "own"}', call_id=f"toolu_{n}") for n in range(3)]
    rig = make_assistant(
        {PRIMARY: [asks_for(*calls), says(GROUNDED)]},
        provider=SpyProvider(team_metrics_result=long_result),
    )

    answer = await ask(rig)

    assert answer.status == "refused"
    assert answer.answer == CANNOT_ANSWER
    assert answer.used_stats == []
    assert answer.used_tools == []
    assert len(rig.calls()) == 1
    assert [r.model_calls for r in caplog.records if hasattr(r, "model_calls")] == [1]


async def test_as04_the_request_to_write_again_names_at_most_twenty_numbers() -> None:
    many = "Values: " + ", ".join(f"{n}.77" for n in range(101, 131)) + "."
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says(many), says(GROUNDED)]})

    await ask(rig)

    correction = rig.calls()[2].messages[-1]["content"]
    assert "120.77" in correction
    assert "121.77" not in correction


async def test_as04_the_request_to_write_again_names_no_endless_number() -> None:
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS), says("The PPDA was " + "7" * 5000), says(GROUNDED)]}
    )

    answer = await ask(rig)

    assert answer.status == "answered"
    correction = rig.calls()[2].messages[-1]["content"]
    assert "7" * 40 in correction
    assert "7" * 41 not in correction


async def test_as15_a_step_that_announces_tools_and_names_none_ends_the_question() -> None:
    rig = make_assistant({PRIMARY: [asks_for(), says(GROUNDED)]})

    answer = await ask(rig)

    assert answer.status == "refused"
    assert len(rig.calls()) == 1


# --- AS-12: the answer as a sequence of events ---------------------------------------


async def test_as12_the_answer_can_be_produced_as_events() -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS, OWN_SHOTS), says(GROUNDED)]})

    events = [
        event
        async for event in rig.service.events(
            question=QUESTION, match_id=MATCH, team_id=TEAM, ctx=COACH
        )
    ]

    assert [(e.type, e.tool, e.found) for e in events[:-1]] == [
        ("tool", "team_metrics", True),
        ("tool", "shots", True),
    ]
    assert events[-1].type == "answer"
    assert events[-1].answer.answer == GROUNDED
    assert events[-1].answer.status == "answered"


async def test_as12_a_reader_who_stops_early_gives_the_quota_back_at_once() -> None:
    rig = make_assistant({PRIMARY: [asks_for(OWN_METRICS), says(GROUNDED)]})
    events = rig.service.events(question=QUESTION, match_id=MATCH, team_id=TEAM, ctx=COACH)

    assert (await anext(events)).type == "tool"
    assert await in_flight(rig.h) == ONE_REQUEST
    await events.aclose()

    assert await in_flight(rig.h) == 0


async def test_as12_a_reader_who_stops_after_a_restart_gives_the_quota_back_at_once() -> None:
    rig = make_assistant({PRIMARY: Fail("timeout"), LOCAL: [asks_for(OWN_METRICS), says("x")]})
    events = rig.service.events(question=QUESTION, match_id=MATCH, team_id=TEAM, ctx=COACH)

    assert [(await anext(events)).type for _ in range(2)] == ["fallback", "tool"]
    await events.aclose()

    assert await in_flight(rig.h) == 0


async def test_as12_an_event_does_not_repeat_the_name_of_a_tool_that_does_not_exist() -> None:
    rig = make_assistant({PRIMARY: [asks_for(tool_call("zq-tool"), OWN_METRICS), says(GROUNDED)]})

    events = [
        event
        async for event in rig.service.events(
            question=QUESTION, match_id=MATCH, team_id=TEAM, ctx=COACH
        )
    ]

    assert [(e.tool, e.found) for e in events[:-1]] == [("unknown", False), ("team_metrics", True)]
    assert events[-1].answer.used_tools == ["team_metrics"]


async def test_as12_an_event_says_when_a_tool_has_no_data() -> None:
    provider = SpyProvider(team_metrics_result=nothing())
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS), says("There are no team metrics.")]}, provider=provider
    )

    events = [
        event
        async for event in rig.service.events(
            question=QUESTION, match_id=MATCH, team_id=TEAM, ctx=COACH
        )
    ]

    assert [(e.type, e.tool, e.found) for e in events[:-1]] == [("tool", "team_metrics", False)]


async def test_as12_ask_returns_the_answer_of_the_last_event() -> None:
    script = {PRIMARY: [asks_for(OWN_METRICS), says(GROUNDED)]}
    by_events = make_assistant(dict(script))
    by_ask = make_assistant(dict(script))

    events = [
        event
        async for event in by_events.service.events(
            question=QUESTION, match_id=MATCH, team_id=TEAM, ctx=COACH
        )
    ]
    answer = await ask(by_ask)

    assert events[-1].answer.model_dump(exclude={"request_id"}) == answer.model_dump(
        exclude={"request_id"}
    )


async def test_as12_no_text_of_the_model_is_an_event_before_it_was_checked() -> None:
    rig = make_assistant(
        {PRIMARY: [asks_for(OWN_METRICS), says("The PPDA was 7.5."), says("The PPDA was 8.")]}
    )
    seen = []

    async def collect() -> None:
        async for event in rig.service.events(
            question=QUESTION, match_id=MATCH, team_id=TEAM, ctx=COACH
        ):
            seen.append(event)

    with pytest.raises(UngroundedAnswer):
        await collect()

    assert [(e.type, e.tool) for e in seen] == [("tool", "team_metrics")]
    assert all(e.answer is None for e in seen)


async def test_as12_a_refused_tool_call_is_an_event_without_data() -> None:
    wrong = tool_call("team_metrics", '{"team": "home"}')
    rig = make_assistant({PRIMARY: [asks_for(wrong), says("x")]})

    events = [
        event
        async for event in rig.service.events(
            question=QUESTION, match_id=MATCH, team_id=TEAM, ctx=COACH
        )
    ]

    assert [(e.type, e.tool, e.found) for e in events[:-1]] == [("tool", "team_metrics", False)]
