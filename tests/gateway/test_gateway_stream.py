"""Gateway: streamed answers and streams that break (GW-05)."""

import math

import pytest

from support.fake_llm import LOCAL, PRIMARY, Fail, Hang, Reply, Stream
from support.gateway_factory import FAST_TIMEOUT, ONE_REQUEST, ask, in_flight, make_gateway
from tacticlens_ai.gateway import AllModelsFailed, QuotaExceeded, StreamEvent
from tacticlens_ai.gateway.llm import ToolCall

QUESTION = "What was our PPDA in this match?"


async def collect(stream) -> list[StreamEvent]:
    return [event async for event in stream]


async def test_gw05_a_stream_delivers_the_pieces_and_ends_with_the_whole_result() -> None:
    h = make_gateway({PRIMARY: Stream(deltas=("PPDA ", "was ", "9.4."))})

    events = await collect(h.gateway.stream(ask()))

    assert [e.type for e in events] == ["delta", "delta", "delta", "done"]
    assert [e.text for e in events[:3]] == ["PPDA ", "was ", "9.4."]
    result = events[-1].result
    assert result.text == "PPDA was 9.4."
    assert (result.cost_micro_usd, result.fallback_used) == (ONE_REQUEST, False)
    (row,) = await h.store.list_records()
    assert (row.status, row.cost_micro_usd, row.cost_estimated) == ("ok", ONE_REQUEST, False)
    assert await in_flight(h) == 0


async def test_gw05_a_streamed_tool_call_arrives_with_the_result() -> None:
    wanted = ToolCall(id="call_1", name="shots", arguments="{}")
    h = make_gateway({PRIMARY: Stream(deltas=(), then=Reply(tool_calls=(wanted,)))})

    events = await collect(h.gateway.stream(ask()))

    assert [e.type for e in events] == ["done"]
    assert events[0].result.tool_calls == (wanted,)


async def test_gw05_a_stream_cut_off_mid_way_ends_with_an_error_event_and_is_not_repeated() -> None:
    h = make_gateway(
        {
            PRIMARY: Stream(deltas=("PPDA ", "was "), then=Fail("connection")),
            LOCAL: Reply(text="from local"),
        }
    )

    events = await collect(h.gateway.stream(ask()))

    assert [e.type for e in events] == ["delta", "delta", "error"]
    assert events[-1].code == "stream_interrupted"
    assert events[-1].message
    assert len(h.client.calls) == 1  # no retry, no fallback: the client holds half an answer
    assert h.sleeps == []


async def test_gw05_the_cut_off_attempt_is_recorded_as_interrupted_with_an_estimated_cost() -> None:
    h = make_gateway({PRIMARY: Stream(deltas=("PPDA ", "was "), then=Fail("connection"))})

    await collect(h.gateway.stream(ask()))

    (row,) = await h.store.list_records()
    assert (row.status, row.error_kind) == ("interrupted", "connection")
    assert row.cost_estimated is True
    # One token per three characters: the question at the input price, the pieces at the
    # output price.
    assert row.cost_micro_usd == math.ceil(len(QUESTION) / 3) * 2 + math.ceil(9 / 3) * 10
    assert await in_flight(h) == 0


async def test_gw05_a_stream_that_just_stops_is_reported_as_interrupted() -> None:
    h = make_gateway({PRIMARY: Stream(deltas=("PPDA ",), then=None)})

    events = await collect(h.gateway.stream(ask()))

    assert [e.type for e in events] == ["delta", "error"]
    (row,) = await h.store.list_records()
    assert (row.status, row.error_kind) == ("interrupted", "incomplete")


async def test_gw05_a_stream_that_stalls_after_its_first_piece_is_cut_off() -> None:
    h = make_gateway(
        {PRIMARY: Stream(deltas=("PPDA ",), then=Hang())}, timeout_seconds=FAST_TIMEOUT
    )

    events = await collect(h.gateway.stream(ask()))

    assert [e.type for e in events] == ["delta", "error"]
    (row,) = await h.store.list_records()
    assert (row.status, row.error_kind) == ("interrupted", "timeout")
    assert len(h.client.calls) == 1


async def test_gw05_a_failure_before_any_output_is_retried_and_then_falls_back() -> None:
    h = make_gateway(
        {
            PRIMARY: Stream(deltas=(), then=Fail("server_error")),
            LOCAL: Stream(deltas=("from ", "local")),
        }
    )

    events = await collect(h.gateway.stream(ask()))

    assert [e.type for e in events] == ["delta", "delta", "done"]
    assert len(h.client.calls_to(PRIMARY)) == 3
    result = events[-1].result
    assert (result.text, result.fallback_used, result.model) == ("from local", True, "local")


async def test_gw05_a_stream_that_never_starts_times_out_and_falls_back() -> None:
    h = make_gateway(
        {PRIMARY: Stream(deltas=(), then=Hang()), LOCAL: Stream(deltas=("local",))},
        timeout_seconds=FAST_TIMEOUT,
    )

    events = await collect(h.gateway.stream(ask()))

    assert [e.type for e in events] == ["delta", "done"]
    assert events[-1].result.fallback_used is True


async def test_gw05_when_no_model_can_start_a_stream_the_error_is_raised_before_any_event() -> None:
    h = make_gateway({PRIMARY: Fail("connection"), LOCAL: Fail("connection")})

    with pytest.raises(AllModelsFailed):
        await anext(h.gateway.stream(ask()))


async def test_gw05_a_refused_request_raises_before_any_event() -> None:
    h = make_gateway()
    await h.store.set_quota("t-01", 0, updated_by="admin-1")

    with pytest.raises(QuotaExceeded):
        await anext(h.gateway.stream(ask()))

    assert h.client.calls == []


async def test_gw05_a_client_that_stops_reading_leaves_a_record_and_frees_its_reservation() -> None:
    h = make_gateway({PRIMARY: Stream(deltas=("PPDA ", "was ", "9.4."))})

    stream = h.gateway.stream(ask())
    first = await anext(stream)
    assert await in_flight(h) == ONE_REQUEST
    await stream.aclose()

    assert first.text == "PPDA "
    (row,) = await h.store.list_records()
    assert (row.status, row.error_kind, row.cost_estimated) == ("interrupted", "abandoned", True)
    assert row.cost_micro_usd == math.ceil(len(QUESTION) / 3) * 2 + math.ceil(5 / 3) * 10
    assert await in_flight(h) == 0


async def test_gw05_a_stream_that_ends_without_any_output_is_retried_and_then_falls_back() -> None:
    h = make_gateway({PRIMARY: Stream(deltas=(), then=None), LOCAL: Stream(deltas=("local",))})

    events = await collect(h.gateway.stream(ask()))

    assert [e.type for e in events] == ["delta", "done"]
    assert len(h.client.calls_to(PRIMARY)) == 3
    assert events[-1].result.fallback_used is True


async def test_gw05_an_empty_piece_is_not_output_and_is_not_passed_on() -> None:
    h = make_gateway(
        {
            PRIMARY: Stream(deltas=("", ""), then=Fail("connection")),
            LOCAL: Stream(deltas=("", "local", "")),
        }
    )

    events = await collect(h.gateway.stream(ask()))

    # Nothing had reached the caller when the primary model failed: retry, then fallback.
    assert len(h.client.calls_to(PRIMARY)) == 3
    assert [(e.type, e.text) for e in events[:-1]] == [("delta", "local")]
    assert events[-1].type == "done"


async def test_gw05_the_providers_stream_is_closed_when_the_caller_stops_reading() -> None:
    h = make_gateway({PRIMARY: Stream(deltas=("PPDA ", "was ", "9.4."))})

    stream = h.gateway.stream(ask())
    await anext(stream)
    assert h.client.open_streams == 1
    await stream.aclose()

    assert h.client.open_streams == 0


async def test_gw05_the_providers_stream_is_closed_after_a_stall() -> None:
    h = make_gateway(
        {PRIMARY: Stream(deltas=("PPDA ",), then=Hang())}, timeout_seconds=FAST_TIMEOUT
    )

    await collect(h.gateway.stream(ask()))

    assert h.client.open_streams == 0


async def test_gw05_a_stream_that_breaks_after_the_provider_began_to_answer_is_not_free() -> None:
    # Thinking and the arguments of a tool call arrive as pieces without text. By then the
    # provider has read the prompt and charges for it, although nothing reached the caller.
    broken = Stream(deltas=("", ""), then=Fail("connection"))
    h = make_gateway({PRIMARY: [broken, broken, broken], LOCAL: Stream(deltas=("local",))})

    events = await collect(h.gateway.stream(ask()))

    # Nothing had reached the caller, so the call is still retried and then sent elsewhere.
    assert [(e.type, e.text) for e in events[:-1]] == [("delta", "local")]
    *failed, answered = await h.store.list_records()
    prompt_only = math.ceil(len(QUESTION) / 3) * 2
    assert [(r.status, r.error_kind) for r in failed] == [("provider_error", "connection")] * 3
    assert [(r.cost_micro_usd, r.cost_estimated) for r in failed] == [(prompt_only, True)] * 3
    assert answered.cost_micro_usd == 0
    result = events[-1].result
    assert (result.cost_micro_usd, result.cost_estimated) == (3 * prompt_only, True)


async def test_gw05_a_stream_that_never_began_costs_nothing() -> None:
    h = make_gateway(
        {PRIMARY: Stream(deltas=(), then=Fail("connection")), LOCAL: Stream(deltas=("local",))}
    )

    await collect(h.gateway.stream(ask()))

    *failed, _ = await h.store.list_records()
    assert [(r.status, r.cost_micro_usd, r.cost_estimated) for r in failed] == [
        ("provider_error", 0, False)
    ] * 3
