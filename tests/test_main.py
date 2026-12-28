"""The service as it starts from its settings: configuration files, stand-ins and routes.

One question goes through the whole service here, the LiteLLM adapter included;
only the HTTP call to the model provider is replaced by LiteLLM's own mock.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import litellm
import pytest
from fastapi import FastAPI
from litellm import ModelResponse
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from support.langfuse_stand_in import SECRET, PromptServer, without_network
from support.waiting import until
from tacticlens_ai.main import create_app
from tacticlens_ai.observability.prompts import publish_prompt
from tacticlens_ai.settings import Settings
from tacticlens_ai.tools.fake import FakeMetricsProvider
from tacticlens_ai.usage import SqliteUsageStore, UsageRecord

KEY = "sk-ant-unit-test-0000-not-a-real-key"
TOKEN = "unit-test-token-coach"  # noqa: S105
TOKENS = json.dumps(
    {
        TOKEN: {"user_id": "u-01", "teams": {"t-01": "coach"}},
        "unit-test-token-player": {"user_id": "u-03", "teams": {"t-01": "player"}},
    }
)
BODY = {"team_id": "t-01", "match_id": "m-001", "question": "How intensively did we press?"}


def settings(tmp_path: Path, **changes: Any) -> Settings:
    values: dict[str, Any] = {
        "ANTHROPIC_API_KEY": KEY,
        "DEV_AUTH_TOKENS": TOKENS,
        "TACTICLENS_USAGE_DB": tmp_path / "usage.sqlite3",
    }
    values.update(changes)
    return Settings(_env_file=None, **values)


async def post(app: FastAPI, body: dict[str, Any], token: str | None = TOKEN) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.post("/assistant/ask", json=body, headers=headers)


def model_answers(monkeypatch: pytest.MonkeyPatch, *steps: dict[str, Any]) -> list[dict[str, Any]]:
    """Let LiteLLM answer with these mocked responses, one per call; returns what was sent."""
    seen: list[dict[str, Any]] = []
    real_acompletion = litellm.acompletion

    async def acompletion(**kwargs: Any) -> Any:
        seen.append(kwargs)
        return await real_acompletion(**kwargs, **steps[len(seen) - 1])

    monkeypatch.setattr(litellm, "acompletion", acompletion)
    return seen


def tool_step(name: str, arguments: str) -> dict[str, Any]:
    call = {
        "id": f"toolu_{name}",
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }
    return {
        "mock_response": ModelResponse(
            model="claude-sonnet-5-6",
            choices=[
                {
                    "index": 0,
                    "finish_reason": "tool_calls",
                    "message": {"role": "assistant", "content": None, "tool_calls": [call]},
                }
            ],
            usage={"prompt_tokens": 2000, "completion_tokens": 100, "total_tokens": 2100},
        )
    }


def test_as10_the_service_starts_from_the_shipped_configuration(tmp_path: Path) -> None:
    app = create_app(settings(tmp_path))

    # No streaming endpoint: that is a decision that is still open (AS-12).
    assert {path: list(methods) for path, methods in app.openapi()["paths"].items()} == {
        "/assistant/ask": ["post"],
        "/health": ["get"],
    }
    assistant = app.state.assistant
    assert assistant.config.model == "primary"
    assert len(assistant.config.system_prompt) > 800
    assert isinstance(app.state.metrics_provider, FakeMetricsProvider)


async def test_as10_one_question_passes_through_the_whole_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = model_answers(
        monkeypatch,
        tool_step("team_metrics", '{"team": "own"}'),
        {"mock_response": "Kartal SK pressed intensively: a PPDA of 9.8."},
    )
    app = create_app(settings(tmp_path))

    response = await post(app, BODY)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer"] == "Kartal SK pressed intensively: a PPDA of 9.8."
    assert body["status"] == "answered"
    assert body["used_tools"] == ["team_metrics"]
    assert [(s["id"], s["value"], s["team"]) for s in body["used_stats"]] == [
        ("ppda", 9.8, "Kartal SK")
    ]
    assert body["model"] == "claude-sonnet-5-6"
    # What reached LiteLLM: the configured model, the tools, and on the second call the
    # tool result of the sample data.
    assert [call["model"] for call in seen] == ["anthropic/claude-sonnet-5-6"] * 2
    assert [tool["function"]["name"] for tool in seen[0]["tools"]] == [
        "team_metrics",
        "shots",
        "player_summary",
        "compare_teams",
    ]
    assert [m["role"] for m in seen[1]["messages"]] == ["system", "user", "assistant", "tool"]
    assert json.loads(seen[1]["messages"][3]["content"])["stats"][2]["value"] == 9.8
    recorded = await SqliteUsageStore(tmp_path / "usage.sqlite3").list_records()
    assert [(r.request_id, r.team_id, r.user_id, r.status) for r in recorded] == [
        (body["request_id"], "t-01", "u-01", "ok")
    ] * 2
    assert sum(r.cost_micro_usd for r in recorded) > 0


async def test_as11_the_sample_data_know_which_matches_a_team_may_read(tmp_path: Path) -> None:
    app = create_app(settings(tmp_path))

    response = await post(app, {**BODY, "match_id": "m-900"})  # a match of team t-02

    assert response.status_code == 403
    assert response.json()["code"] == "forbidden"


async def test_as13_roles_come_from_the_token_table(tmp_path: Path) -> None:
    app = create_app(settings(tmp_path))

    response = await post(app, BODY, token="unit-test-token-player")  # noqa: S106

    assert response.status_code == 403


async def test_as14_without_a_token_table_nobody_gets_in(tmp_path: Path) -> None:
    app = create_app(settings(tmp_path, DEV_AUTH_TOKENS=None))

    response = await post(app, BODY)

    assert response.status_code == 401


async def test_as16_without_an_api_key_and_without_a_local_model_the_reply_is_503(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No key: Claude is not called at all. The local model is asked and is not there.
    seen = model_answers(
        monkeypatch,
        {
            "mock_response": litellm.APIConnectionError(
                message="x", llm_provider="ollama", model="m"
            )
        },
    )
    app = create_app(settings(tmp_path, ANTHROPIC_API_KEY=None))

    response = await post(app, BODY)

    assert response.status_code == 503
    assert response.json()["code"] == "all_models_failed"
    assert [call["model"] for call in seen] == ["ollama_chat/llama3.1:8b"]


def test_as17_a_metrics_provider_setting_that_cannot_work_stops_the_start(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="TACTICLENS_METRICS_PROVIDER"):
        create_app(settings(tmp_path, TACTICLENS_METRICS_PROVIDER="no.such.module:Provider"))


def test_as15_an_assistant_configuration_that_cannot_work_stops_the_start(tmp_path: Path) -> None:
    broken = tmp_path / "assistant.toml"
    broken.write_text('system_prompt_file = "missing.md"\n', encoding="utf-8")

    with pytest.raises(ValueError, match=r"missing\.md"):
        create_app(settings(tmp_path, TACTICLENS_ASSISTANT_CONFIG=broken))


# --- the stop ---------------------------------------------------------------------------


def cut_off_question(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch, write: Callable[[UsageRecord], Awaitable[None]]
) -> Callable[[], Awaitable[None]]:
    """A question whose model does not answer until the server gives it up."""
    asked = asyncio.Event()

    async def silent(**_: Any) -> None:
        asked.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(litellm, "acompletion", silent)
    monkeypatch.setattr(app.state.gateway._store, "record", write)

    async def cut_off() -> None:
        question = asyncio.create_task(post(app, BODY))
        await asked.wait()
        question.cancel()  # uvicorn does that when --timeout-graceful-shutdown is over

    return cut_off


async def test_gw07_a_question_that_the_stop_cuts_off_is_recorded_before_the_service_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(settings(tmp_path))
    written: list[UsageRecord] = []

    async def write(row: UsageRecord) -> None:
        await asyncio.sleep(0.1)  # a database on the network
        written.append(row)

    cut_off = cut_off_question(app, monkeypatch, write)
    async with app.router.lifespan_context(app):
        await cut_off()

    (row,) = written  # after this line the process is gone
    assert (row.status, row.error_kind) == ("interrupted", "abandoned")
    assert row.cost_micro_usd > 0


async def test_gw07_a_record_that_cannot_be_written_does_not_hold_up_the_stop_and_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("tacticlens_ai.main.LAST_RECORDS_SECONDS", 0.05)
    app = create_app(settings(tmp_path))

    async def write(row: UsageRecord) -> None:
        await asyncio.sleep(30)

    cut_off = cut_off_question(app, monkeypatch, write)
    async with asyncio.timeout(5), app.router.lifespan_context(app):
        await cut_off()

    (alert,) = [r for r in caplog.records if getattr(r, "alert", "") == "usage_record_failed"]
    assert "1 question(s)" in alert.getMessage()


# --- monitoring -------------------------------------------------------------------------


async def test_ob01_without_langfuse_keys_the_service_answers_and_traces_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_answers(
        monkeypatch,
        tool_step("team_metrics", '{"team": "own"}'),
        {"mock_response": "Kartal SK pressed intensively: a PPDA of 9.8."},
    )
    app = create_app(settings(tmp_path))

    async with app.router.lifespan_context(app):
        response = await post(app, BODY)

    assert response.status_code == 200, response.text
    assert app.state.monitoring.tracing is None


async def test_ob01_with_langfuse_keys_the_service_traces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exporter = InMemorySpanExporter()
    prompts = PromptServer()
    monkeypatch.setattr("langfuse.Langfuse", without_network(exporter, prompts))
    model_answers(
        monkeypatch,
        tool_step("team_metrics", '{"team": "own"}'),
        {"mock_response": "Kartal SK pressed intensively: a PPDA of 9.8."},
    )
    keys = {"LANGFUSE_PUBLIC_KEY": "pk-lf-test-main", "LANGFUSE_SECRET_KEY": SECRET}
    app = create_app(settings(tmp_path, **keys))

    async with app.router.lifespan_context(app):
        response = await post(app, BODY)

    assert response.status_code == 200, response.text
    # Stopping the service has sent what was still waiting.
    names = [span.name for span in exporter.get_finished_spans()]
    assert sorted(names) == ["assistant-question", "model-call", "model-call"]
    # The version in Langfuse was looked up when the service started.
    label = f"text-{app.state.assistant.config.prompt_version}"
    assert [r.url.params["label"] for r in prompts.requests] == [label]


def with_langfuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prompts: PromptServer, key: str
) -> tuple[FastAPI, InMemorySpanExporter]:
    """The service with tracing, and a model that answers one question."""
    exporter = InMemorySpanExporter()
    monkeypatch.setattr("langfuse.Langfuse", without_network(exporter, prompts))
    model_answers(
        monkeypatch,
        tool_step("team_metrics", '{"team": "own"}'),
        {"mock_response": "Kartal SK pressed intensively: a PPDA of 9.8."},
    )
    keys = {"LANGFUSE_PUBLIC_KEY": key, "LANGFUSE_SECRET_KEY": SECRET}
    return create_app(settings(tmp_path, **keys)), exporter


async def test_ob09_a_prompt_that_is_published_later_is_linked_without_a_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tacticlens_ai.main.LINK_AGAIN_SECONDS", 0.01)
    prompts = PromptServer()
    app, exporter = with_langfuse(tmp_path, monkeypatch, prompts, "pk-lf-test-later")
    config = app.state.assistant.config
    tracing = app.state.monitoring.tracing

    async with app.router.lifespan_context(app):
        await until(lambda: len(prompts.requests) > 1)  # not there, and asked again
        await asyncio.to_thread(publish_prompt, tracing.client, config.prompt, config.system_prompt)
        await until(lambda: config.prompt in tracing._linked)
        asked = len(prompts.requests)
        assert (await post(app, BODY)).status_code == 200
        await asyncio.sleep(0.05)
        assert len(prompts.requests) == asked  # found: no reason to ask any more

    calls = [span for span in exporter.get_finished_spans() if span.name == "model-call"]
    assert [c.attributes["langfuse.observation.prompt.name"] for c in calls] == [
        config.prompt.name
    ] * 2


async def test_ob07_the_start_and_the_answers_do_not_wait_for_langfuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts = PromptServer()
    prompts.answers.clear()
    app, _ = with_langfuse(tmp_path, monkeypatch, prompts, "pk-lf-test-slow")

    async with app.router.lifespan_context(app):
        response = await post(app, BODY)
        assert not prompts.answers.is_set()
        prompts.answers.set()

    assert response.status_code == 200, response.text
