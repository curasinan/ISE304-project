"""Gateway: what is written about every model call, and what is not (GW-07)."""

import asyncio
import collections
import logging
import math
import uuid
from pathlib import Path

import pytest

from support.fake_llm import LOCAL, PRIMARY, Crash, Fail, Hang, Reply
from support.gateway_factory import NOW, ONE_REQUEST, ask, in_flight, make_gateway
from tacticlens_ai.gateway.llm import ToolCall
from tacticlens_ai.usage import SqliteUsageStore

QUESTION = "What was our PPDA in this match?"


async def test_gw07_the_record_names_who_why_which_model_the_tokens_cost_and_latency() -> None:
    h = make_gateway({PRIMARY: Reply(delay=0.02)})

    result = await h.gateway.complete(ask(team_id="t-07", user_id="u-42", purpose="report"))

    (row,) = await h.store.list_records()
    assert (row.team_id, row.user_id, row.purpose) == ("t-07", "u-42", "report")
    assert row.model == PRIMARY
    assert (row.input_tokens, row.output_tokens) == (100, 50)
    assert (row.cost_micro_usd, row.cost_estimated) == (700, False)
    assert isinstance(row.latency_ms, int)
    assert 15 <= row.latency_ms < 5000
    assert (row.status, row.error_kind) == ("ok", None)
    assert row.created_at == NOW
    assert (row.request_id, row.attempt_no) == (result.request_id, 1)
    assert uuid.UUID(row.attempt_id)
    assert uuid.UUID(row.request_id)
    assert result.latency_ms >= row.latency_ms


async def test_gw07_every_attempt_of_a_request_has_its_own_record() -> None:
    h = make_gateway({PRIMARY: Fail("server_error"), LOCAL: Reply()})

    result = await h.gateway.complete(ask())

    rows = await h.store.list_records()
    assert [(r.attempt_no, r.model, r.status, r.error_kind) for r in rows] == [
        (1, PRIMARY, "provider_error", "server_error"),
        (2, PRIMARY, "provider_error", "server_error"),
        (3, PRIMARY, "provider_error", "server_error"),
        (4, LOCAL, "ok", None),
    ]
    assert len({r.attempt_id for r in rows}) == 4
    assert {r.request_id for r in rows} == {result.request_id}


async def test_gw07_all_model_calls_of_one_question_share_one_request_id() -> None:
    h = make_gateway({PRIMARY: [Fail("rate_limited"), Reply(), Reply()]})

    async with h.gateway.admission(team_id="t-01", purpose="assistant") as admission:
        first = await h.gateway.complete(ask(), admission=admission)
        second = await h.gateway.complete(ask(), admission=admission)

    rows = await h.store.list_records()
    assert [(r.request_id, r.attempt_no, r.status) for r in rows] == [
        (admission.request_id, 1, "provider_error"),
        (admission.request_id, 2, "ok"),
        (admission.request_id, 3, "ok"),
    ]
    assert first.request_id == second.request_id == admission.request_id


async def test_gw07_a_caller_can_bring_its_own_request_id() -> None:
    h = make_gateway()
    request_id = str(uuid.uuid4())

    async with h.gateway.admission(
        team_id="t-01", purpose="assistant", request_id=request_id
    ) as admission:
        result = await h.gateway.complete(ask(), admission=admission)

    assert result.request_id == request_id
    assert [r.request_id for r in await h.store.list_records()] == [request_id]


async def test_gw07_a_request_whose_caller_goes_away_is_still_recorded() -> None:
    h = make_gateway({PRIMARY: Hang()})

    task = asyncio.create_task(h.gateway.complete(ask()))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    (row,) = await h.store.list_records()
    assert (row.status, row.error_kind, row.cost_estimated) == ("interrupted", "abandoned", True)
    assert row.cost_micro_usd == math.ceil(len(QUESTION) / 3) * 2
    assert await in_flight(h) == 0
    assert h.client.calls_to(LOCAL) == []


async def test_gw07_missing_token_counts_of_a_paid_model_give_an_estimated_cost() -> None:
    h = make_gateway({PRIMARY: Reply(text="x" * 30, input_tokens=None, output_tokens=None)})

    result = await h.gateway.complete(ask())

    (row,) = await h.store.list_records()
    assert (row.input_tokens, row.output_tokens) == (None, None)
    assert row.cost_estimated is True
    # One token per three characters: the question at the input price, the answer at the
    # output price.
    assert row.cost_micro_usd == math.ceil(len(QUESTION) / 3) * 2 + 10 * 10
    assert result.cost_estimated is True


async def test_gw07_the_local_model_is_recorded_with_a_cost_of_zero() -> None:
    h = make_gateway({LOCAL: Reply(input_tokens=None, output_tokens=None)})

    await h.gateway.complete(ask(model="local"))

    (row,) = await h.store.list_records()
    assert (row.model, row.cost_micro_usd, row.cost_estimated) == (LOCAL, 0, False)


async def test_gw07_neither_the_question_nor_the_answer_is_written_to_the_store(
    tmp_path: Path,
) -> None:
    store = SqliteUsageStore(tmp_path / "usage.sqlite3")
    h = make_gateway({PRIMARY: Reply(text="ANSWER-7731-PRIVATE")}, store=store)

    await h.gateway.complete(ask(messages=[{"role": "user", "content": "QUESTION-9917-PRIVATE"}]))
    store.close()

    written = b"".join(path.read_bytes() for path in sorted(tmp_path.iterdir()))  # noqa: ASYNC240
    assert b"u-01" in written  # the record itself is there
    assert b"QUESTION-9917" not in written
    assert b"ANSWER-7731" not in written


async def test_gw07_the_log_names_the_failure_but_carries_no_message_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    h = make_gateway({PRIMARY: Fail("auth"), LOCAL: Reply(text="ANSWER-7731-PRIVATE")})

    with caplog.at_level(logging.DEBUG):
        await h.gateway.complete(
            ask(messages=[{"role": "user", "content": "QUESTION-9917-PRIVATE"}])
        )

    assert "auth" in caplog.text
    assert "QUESTION-9917" not in caplog.text
    assert "ANSWER-7731" not in caplog.text


@pytest.mark.parametrize(("input_tokens", "output_tokens"), [(None, 50), (100, None)])
async def test_gw07_one_missing_token_count_is_enough_to_make_the_cost_an_estimate(
    input_tokens: int | None, output_tokens: int | None
) -> None:
    reply = Reply(text="x" * 30, input_tokens=input_tokens, output_tokens=output_tokens)
    h = make_gateway({PRIMARY: reply})

    await h.gateway.complete(ask())

    (row,) = await h.store.list_records()
    assert (row.input_tokens, row.output_tokens) == (input_tokens, output_tokens)
    assert row.cost_estimated is True
    assert row.cost_micro_usd == math.ceil(len(QUESTION) / 3) * 2 + 10 * 10


class TroubledStore:
    """A usage store whose calls can be slow or fail, as a remote or a locked database would."""

    def __init__(self, *, delay: float = 0.0) -> None:
        self._inner = SqliteUsageStore(":memory:")
        self._delay = delay
        self.fail_record = False
        self.fail_release = False
        # Set when a call of that name has begun, so a test can act in the middle of it.
        self.entered: dict[str, asyncio.Event] = collections.defaultdict(asyncio.Event)

    def __getattr__(self, name: str):
        method = getattr(self._inner, name)
        if name == "list_records" or not asyncio.iscoroutinefunction(method):
            return method

        async def call(*args, **kwargs):
            self.entered[name].set()
            if self._delay:
                await asyncio.sleep(self._delay)
            if getattr(self, f"fail_{name}", False):
                raise OSError("disk I/O error")
            return await method(*args, **kwargs)

        return call


async def test_gw07_when_a_record_cannot_be_written_the_answer_still_arrives_with_an_alert(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = TroubledStore()
    store.fail_record = True
    h = make_gateway(store=store)

    with caplog.at_level(logging.ERROR, logger="tacticlens_ai.gateway"):
        result = await h.gateway.complete(ask())

    assert result.text == "answer"
    (alert,) = [r for r in caplog.records if getattr(r, "alert", None) == "usage_record_failed"]
    assert (alert.model, alert.status, alert.cost_micro_usd) == (PRIMARY, "ok", ONE_REQUEST)
    assert (alert.input_tokens, alert.output_tokens) == (100, 50)
    assert alert.request_id == result.request_id
    assert QUESTION not in caplog.text
    # The spend is not in the store. Its share of the quota therefore stays held until it
    # runs out by itself, instead of being given back at once.
    assert await in_flight(h) == ONE_REQUEST


async def test_gw07_a_store_failure_does_not_hide_that_the_request_was_cancelled() -> None:
    store = TroubledStore()
    store.fail_record = True
    h = make_gateway({PRIMARY: Hang()}, store=store)

    task = asyncio.create_task(h.gateway.complete(ask()))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert task.cancelled()


async def test_gw07_when_the_held_amount_cannot_be_given_back_the_answer_still_arrives() -> None:
    store = TroubledStore()
    store.fail_release = True
    h = make_gateway(store=store)

    result = await h.gateway.complete(ask())

    assert result.text == "answer"
    assert len(await h.store.list_records()) == 1


async def test_gw07_a_second_cancellation_does_not_lose_the_record_of_the_abandoned_call() -> None:
    # With a store whose calls take time (a database on the network) a request can be
    # cancelled again while its abandoned call is being written down.
    h = make_gateway({PRIMARY: Hang()}, store=TroubledStore(delay=0.02))

    task = asyncio.create_task(h.gateway.complete(ask()))
    await asyncio.sleep(0.1)  # admitted, and waiting for the model
    task.cancel()
    await asyncio.sleep(0.005)  # the abandoned call is being recorded
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.1)  # the cleanup that had begun runs to its end

    (row,) = await h.store.list_records()
    assert (row.status, row.error_kind) == ("interrupted", "abandoned")
    assert await in_flight(h) == 0


async def test_gw07_an_unexpected_error_of_the_model_client_is_recorded_like_a_failed_call(
    caplog: pytest.LogCaptureFixture,
) -> None:
    h = make_gateway({PRIMARY: Crash(RuntimeError("unexpected: the question was ..."))})

    with caplog.at_level(logging.ERROR, logger="tacticlens_ai.gateway"):
        result = await h.gateway.complete(ask())

    assert result.fallback_used is True
    rows = await h.store.list_records()
    assert [(r.model, r.status, r.error_kind) for r in rows] == [
        (PRIMARY, "provider_error", "server_error"),
        (PRIMARY, "provider_error", "server_error"),
        (PRIMARY, "provider_error", "server_error"),
        (LOCAL, "ok", None),
    ]
    # The kind of error is logged; its text could hold a part of a message.
    assert "RuntimeError" in caplog.text
    assert "the question was" not in caplog.text


async def test_gw09_a_caller_that_leaves_while_the_held_amount_is_given_back_does_not_keep_it() -> (
    None
):
    # With a store whose calls take time, the caller can go away at the very end of a
    # request. What the request held has to be given back all the same.
    store = TroubledStore(delay=0.02)
    h = make_gateway(store=store)

    task = asyncio.create_task(h.gateway.complete(ask()))
    await store.entered["release"].wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.1)  # the cleanup that had begun runs to its end

    assert await in_flight(h) == 0


async def test_gw09_the_same_holds_for_an_admission_that_the_caller_opened_itself() -> None:
    store = TroubledStore(delay=0.02)
    h = make_gateway(store=store)

    async def question() -> None:
        async with h.gateway.admission(team_id="t-01", purpose="assistant") as admission:
            await h.gateway.complete(ask(), admission=admission)

    task = asyncio.create_task(question())
    await store.entered["release"].wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.1)

    assert await in_flight(h) == 0


async def test_gw07_the_arguments_of_a_tool_call_count_as_output_in_an_estimated_cost() -> None:
    arguments = '{"match_id": "m-001", "team": "home"}'
    tool_call = ToolCall(id="call_1", name="shots", arguments=arguments)
    reply = Reply(text="", tool_calls=(tool_call,), input_tokens=None, output_tokens=None)
    h = make_gateway({PRIMARY: reply})

    result = await h.gateway.complete(ask())

    assert result.cost_estimated is True
    assert result.cost_micro_usd == (
        math.ceil(len(QUESTION) / 3) * 2 + math.ceil(len(arguments) / 3) * 10
    )
