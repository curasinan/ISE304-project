"""Asking the real assistant one question of the set (evals/evaluation/host.py)."""

import asyncio
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from evaluation.dataset import load_questions
from evaluation.host import Host, build_host
from evaluation.library import TEAM
from evaluation.metered import worst_case_micro_usd
from support.assistant_factory import asks_for, says, tool_call
from support.fake_llm import CHEAP, PRIMARY, Fail, FakeLLMClient, Reply
from support.observers import Recorder
from tacticlens_ai.assistant.config import load_assistant_config
from tacticlens_ai.gateway import load_gateway_config
from tacticlens_ai.observability.events import Observer
from tacticlens_ai.usage import SqliteUsageStore

ROOT = Path(__file__).parents[2]
QUESTIONS = load_questions(ROOT / "evals/datasets/dev.yaml")
COMPARE = tool_call("compare_teams")
TOKENS = {"input_tokens": 1000, "output_tokens": 100}  # 3000 micro-USD on the primary model


async def no_wait(_: float) -> None:
    return None


async def host(
    *steps: Any,
    cap: int = 10**7,
    monthly: int = 10**8,
    model: str = "primary",
    observers: Sequence[Observer] = (),
) -> Host:
    provider_model = {"primary": PRIMARY, "cheap": CHEAP}[model]
    built = await build_host(
        client=FakeLLMClient({provider_model: list(steps)}),
        store=SqliteUsageStore(":memory:"),
        gateway_config=load_gateway_config(ROOT / "config/models.toml"),
        assistant_config=load_assistant_config(ROOT / "config/assistant.toml"),
        questions=QUESTIONS,
        model=model,
        cap_micro_usd=cap,
        monthly_micro_usd=monthly,
        sleep=no_wait,
        observers=observers,
    )
    return built


async def test_the_answer_comes_with_everything_the_checks_need() -> None:
    text = "Your possession was 54.3 and theirs was 45.7."
    asked = await host(asks_for(COMPARE, **TOKENS), says(text, **TOKENS))
    reply = await asked.answer("dev-01")
    given = reply["output"]
    assert given["answer"] == text
    assert given["status"] == "answered"
    assert {stat["value"] for stat in given["used_stats"]} >= {54.3, 45.7}
    (result,) = given["tool_results"]
    assert len(json.loads(result)["stats"]) == 24
    assert given["model"] == "claude-sonnet-5-6"
    assert given["model_calls"] == 2
    assert given["cost_micro_usd"] == 6000
    assert given["latency_ms"] >= 0
    assert given["held_back"] == []


async def test_the_answer_time_is_the_time_a_user_would_have_waited() -> None:
    slow = Reply("Your possession was 54.3.", **TOKENS, delay=0.2)
    alone = await host(slow, slow)
    await alone.answer("dev-01")
    model = load_gateway_config(ROOT / "config/models.toml").models["primary"]
    most = worst_case_micro_usd(model, alone.client._inner.calls[0])
    # Two questions at once and a cap that has room for one call: the second one waits for
    # the cap, which is a matter of the evaluation and not of the assistant.
    asked = await host(*[slow] * 4, cap=int(most * 1.5))
    replies = await asyncio.gather(asked.answer("dev-01"), asked.answer("dev-02"))
    times = [reply["output"]["latency_ms"] / reply["output"]["model_calls"] for reply in replies]
    assert min(times) >= 195
    assert max(times) < 300


async def test_a_question_counts_for_the_evaluation_team_and_its_purpose() -> None:
    asked = await host(asks_for(COMPARE), says("Your possession was 54.3."))
    await asked.answer("dev-01")
    rows = await asked.store.list_records()
    assert {(row.team_id, row.user_id, row.purpose) for row in rows} == {
        (TEAM, "evaluation", "evaluation")
    }


async def test_the_cheap_model_is_asked_when_the_run_names_it() -> None:
    asked = await host(asks_for(COMPARE), says("Your possession was 54.3."), model="cheap")
    assert (await asked.answer("dev-01"))["output"]["model"] == "claude-haiku-5-5"


async def test_an_answer_that_was_held_back_is_a_result_and_its_text_is_kept() -> None:
    drafts = ["Your possession was about 54.", "It was 55."]
    asked = await host(asks_for(COMPARE), *map(says, drafts))
    given = (await asked.answer("dev-01"))["output"]
    assert (given["status"], given["answer"]) == ("rejected", "")
    assert given["held_back"] == drafts


async def test_a_corrected_answer_shows_what_was_held_back_before() -> None:
    asked = await host(asks_for(COMPARE), says("It was 55."), says("It was 54.3."))
    given = (await asked.answer("dev-01"))["output"]
    assert (given["status"], given["answer"]) == ("answered", "It was 54.3.")
    assert given["held_back"] == ["It was 55."]


async def test_ev10_a_provider_that_cannot_be_reached_is_an_error_with_its_reason() -> None:
    asked = await host(*[Fail("connection")] * 9)
    reply = await asked.answer("dev-01")
    assert set(reply) == {"error"}
    assert "all_models_failed" in reply["error"]
    assert "connection" in reply["error"]


async def test_ev07_a_question_after_the_cap_is_an_error_that_names_the_cap() -> None:
    asked = await host(Reply("never"), cap=10)
    reply = await asked.answer("dev-01")
    assert "cost cap" in reply["error"]
    assert asked.client.spent_micro_usd == 0


async def test_ev10_the_monthly_budget_of_the_evaluation_stops_a_run() -> None:
    asked = await host(Reply("never"), monthly=100)
    reply = await asked.answer("dev-01")
    assert "quota_exceeded" in reply["error"]
    assert asked.client.spent_micro_usd == 0


async def test_an_unknown_question_is_an_error() -> None:
    asked = await host()
    assert "dev-99" in (await asked.answer("dev-99"))["error"]


async def exchange(asked: Host, line: bytes) -> dict[str, Any]:
    """One request over the connection handler, without a network."""
    reader = asyncio.StreamReader()
    reader.feed_data(line)
    reader.feed_eof()
    sent = bytearray()

    class Writer:
        def write(self, data: bytes) -> None:
            sent.extend(data)

        async def drain(self) -> None: ...

        def close(self) -> None: ...

        async def wait_closed(self) -> None: ...

    await asked.handle(reader, Writer())  # type: ignore[arg-type]
    return json.loads(sent)


async def test_a_request_line_is_answered_with_one_line() -> None:
    asked = await host(asks_for(COMPARE), says("Your possession was 54.3."))
    reply = await exchange(asked, b'{"id": "dev-01"}\n')
    assert reply["output"]["answer"] == "Your possession was 54.3."


@pytest.mark.parametrize("line", [b"", b"x\n", b"[]\n", b"{}\n"])
async def test_a_request_that_cannot_be_read_is_an_error(line: bytes) -> None:
    assert "error" in await exchange(await host(), line)


async def test_a_fault_of_the_evaluation_itself_is_an_error_and_not_silence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked = await host()

    async def broken(_: str) -> dict[str, Any]:
        raise KeyError("a bug")

    monkeypatch.setattr(asked, "answer", broken)
    assert "KeyError" in (await exchange(asked, b'{"id": "dev-01"}\n'))["error"]


async def test_a_monitor_sees_the_calls_of_a_run() -> None:
    # FR-38: the calls of an evaluation can be traced like any other.
    seen = Recorder()
    built = await host(asks_for(COMPARE), says("no numbers"), observers=[seen])

    await built.answer("dev-01")

    assert [event.purpose for event in seen.of("call_started")] == ["evaluation"] * 2
    assert [event.purpose for event in seen.of("question_finished")] == ["evaluation"]
