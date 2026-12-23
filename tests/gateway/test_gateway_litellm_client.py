"""The LiteLLM adapter, run against the real LiteLLM library with a mocked provider (GW-14).

``litellm.acompletion`` is the real function. The fixture only adds LiteLLM's own
``mock_response`` argument to the call, so that no request leaves the machine, and
writes down the arguments the adapter passed.
"""

import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import litellm
import pytest
from litellm import ModelResponse
from pydantic import SecretStr

from support.fake_llm import LOCAL, PRIMARY
from support.gateway_factory import ask, config_data
from tacticlens_ai.gateway import GatewayConfig, build_gateway
from tacticlens_ai.gateway.client import LiteLLMClient
from tacticlens_ai.gateway.llm import ModelCall, ProviderError, RawResponse, ToolCall
from tacticlens_ai.settings import Settings
from tacticlens_ai.usage import SqliteUsageStore

KEY = "sk-ant-unit-test-0000-not-a-real-key"
MESSAGES = [{"role": "user", "content": "What was our PPDA in this match?"}]
TOOLS = [{"type": "function", "function": {"name": "shots", "parameters": {"type": "object"}}}]


class Provider:
    """What the mocked provider does, and what the adapter asked LiteLLM for."""

    def __init__(self) -> None:
        self.mock: dict[str, Any] = {"mock_response": "PPDA was 9.4."}
        self.seen: list[dict[str, Any]] = []
        self.closed = 0  # LiteLLM streams that the adapter closed
        # When set: the server-sent events of one streamed Claude answer (see anthropic_stream).
        self.events: list[dict[str, Any]] | None = None


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Provider:
    provider = Provider()
    real_acompletion = litellm.acompletion

    async def acompletion(**kwargs: Any) -> Any:
        provider.seen.append(kwargs)
        if provider.events is not None:
            return anthropic_stream(provider.events)
        response = await real_acompletion(**kwargs, **provider.mock)
        if kwargs.get("stream"):
            real_close = response.aclose

            async def aclose() -> None:
                provider.closed += 1
                await real_close()

            response.aclose = aclose
        return response

    monkeypatch.setattr(litellm, "acompletion", acompletion)
    return provider


def anthropic_stream(events: list[dict[str, Any]]) -> Any:
    """What LiteLLM returns for a streamed Claude call whose answer is these events.

    The events go through LiteLLM's own parser for Anthropic's event stream, so the
    adapter sees the chunks it would see in production, without a network.
    """
    from litellm.litellm_core_utils.litellm_logging import Logging
    from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper
    from litellm.llms.anthropic.chat.handler import ModelResponseIterator

    async def lines() -> AsyncIterator[str]:
        for event in events:
            yield "data: " + json.dumps(event)

    logging_obj = Logging(
        model="claude-sonnet-5-6",
        messages=MESSAGES,
        stream=True,
        call_type="acompletion",
        start_time=time.time(),
        litellm_call_id=str(uuid.uuid4()),
        function_id="unit-test",
    )
    logging_obj.model_call_details["litellm_params"] = {}
    return CustomStreamWrapper(
        completion_stream=ModelResponseIterator(
            streaming_response=lines(), sync_stream=False, json_mode=False
        ),
        model="claude-sonnet-5-6",
        custom_llm_provider="anthropic",
        logging_obj=logging_obj,
        stream_options={"include_usage": True},
    )


def block(index: int, kind: dict[str, Any], *deltas: dict[str, Any]) -> list[dict[str, Any]]:
    """The events of one content block of a streamed Claude answer."""
    return [
        {"type": "content_block_start", "index": index, "content_block": kind},
        *({"type": "content_block_delta", "index": index, "delta": delta} for delta in deltas),
        {"type": "content_block_stop", "index": index},
    ]


def ending(stop_reason: str) -> list[dict[str, Any]]:
    delta = {"stop_reason": stop_reason, "stop_sequence": None}
    return [
        {"type": "message_delta", "delta": delta, "usage": {"output_tokens": 40}},
        {"type": "message_stop"},
    ]


START = {
    "type": "message_start",
    "message": {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-6",
        "content": [],
        "stop_reason": None,
        "usage": {"input_tokens": 30, "output_tokens": 1},
    },
}
THINKING = block(
    0,
    {"type": "thinking", "thinking": "", "signature": ""},
    {"type": "thinking_delta", "thinking": "first "},
    {"type": "thinking_delta", "thinking": "second"},
    {"type": "signature_delta", "signature": "SIG"},
)
TEXT = block(1, {"type": "text", "text": ""}, {"type": "text_delta", "text": "PPDA was 9.4."})
TOOL_CALL = block(
    0,
    {"type": "tool_use", "id": "toolu_1", "name": "shots", "input": {}},
    {"type": "input_json_delta", "partial_json": '{"match_id": "'},
    {"type": "input_json_delta", "partial_json": 'm-1"}'},
)
OVERLOADED = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}


def as_litellm_maps_it(provider: str, status: int, body: str) -> Exception:
    """The exception LiteLLM raises for this HTTP answer of a provider (its own mapping)."""
    from litellm.litellm_core_utils.exception_mapping_utils import exception_type
    from litellm.llms.anthropic.common_utils import AnthropicError
    from litellm.llms.ollama.common_utils import OllamaError

    original = (
        AnthropicError(status_code=status, message=body)
        if provider == "anthropic"
        else OllamaError(status_code=status, message=body, headers={})
    )
    try:
        exception_type(
            model="m",
            original_exception=original,
            custom_llm_provider=provider,
            completion_kwargs={"messages": MESSAGES},
            extra_kwargs={},
        )
    except Exception as mapped:
        return mapped
    raise AssertionError("LiteLLM mapped the error to nothing")


def anthropic_error(kind: str, message: str) -> str:
    return json.dumps({"type": "error", "error": {"type": kind, "message": message}})


def make_client(key: str | None = KEY) -> LiteLLMClient:
    config = GatewayConfig.model_validate(config_data())
    return LiteLLMClient(config, anthropic_api_key=SecretStr(key) if key else None)


def call(model: str = PRIMARY, **changes: Any) -> ModelCall:
    values: dict[str, Any] = {
        "model": model,
        "api_base": "https://api.anthropic.com" if model == PRIMARY else "http://localhost:11434",
        "messages": MESSAGES,
        "tools": None,
        "max_tokens": 256,
        "timeout": 7.5,
    }
    values.update(changes)
    return ModelCall(**values)


def api_error(status: int) -> litellm.APIError:
    """A provider error that LiteLLM knows only by its HTTP status."""
    return litellm.APIError(
        status_code=status, message=f"HTTP {status}", llm_provider="anthropic", model="m"
    )


def http_error(status: int) -> httpx.Response:
    return httpx.Response(
        status, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    )


async def read(stream: AsyncIterator) -> tuple[list[str], RawResponse | None]:
    """Every piece of text the stream delivered, and its final response."""
    texts, final = [], None
    async for chunk in stream:
        if chunk.final is not None:
            final = chunk.final
        else:
            texts.append(chunk.text)
    return texts, final


def answer(message: dict[str, Any]) -> ModelResponse:
    return ModelResponse(
        model="claude-sonnet-5-6",
        choices=[{"index": 0, "finish_reason": "tool_calls", "message": message}],
        usage={"prompt_tokens": 321, "completion_tokens": 45, "total_tokens": 366},
    )


async def test_gw14_a_plain_answer_is_translated_with_its_token_counts(provider: Provider) -> None:
    response = await make_client().complete(call())

    assert response.text == "PPDA was 9.4."
    assert response.tool_calls == ()
    assert response.finish_reason == "stop"
    # LiteLLM's mock reports 10 input and 20 output tokens.
    assert (response.input_tokens, response.output_tokens) == (10, 20)
    # Plain data without empty fields: exactly what goes back into the conversation.
    assert response.message == {"role": "assistant", "content": "PPDA was 9.4."}


async def test_gw14_every_call_sets_the_model_address_timeout_and_token_limit(
    provider: Provider,
) -> None:
    await make_client().complete(call(tools=TOOLS))

    (sent,) = provider.seen
    assert sent["model"] == PRIMARY
    assert sent["api_base"] == "https://api.anthropic.com"
    assert sent["timeout"] == 7.5
    assert sent["max_tokens"] == 256
    assert sent["messages"] == MESSAGES
    assert sent["tools"] == TOOLS
    assert sent["api_key"] == KEY


async def test_gw14_retries_and_fallbacks_of_litellm_itself_stay_switched_off(
    provider: Provider,
) -> None:
    await make_client().complete(call())

    (sent,) = provider.seen
    assert sent["num_retries"] == 0
    assert "fallbacks" not in sent
    assert "context_window_fallback_dict" not in sent
    # Parameters that Claude Sonnet 5.6 rejects with an HTTP 400 are never sent.
    assert not {"temperature", "top_p", "tool_choice", "thinking"} & sent.keys()


async def test_gw14_a_call_without_tools_sends_no_tools_argument(provider: Provider) -> None:
    await make_client().complete(call())

    assert "tools" not in provider.seen[0]


async def test_gw14_tool_calls_are_translated_and_the_message_can_be_sent_back(
    provider: Provider,
) -> None:
    provider.mock = {
        "mock_response": "",
        "mock_tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "shots", "arguments": '{"match_id": "m-001"}'},
            }
        ],
    }

    response = await make_client().complete(call(tools=TOOLS))

    assert response.tool_calls == (
        ToolCall(id="call_1", name="shots", arguments='{"match_id": "m-001"}'),
    )
    assert response.message["tool_calls"] == [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "shots", "arguments": '{"match_id": "m-001"}'},
        }
    ]
    json.dumps(response.message)  # plain data, ready to be appended to the conversation


async def test_gw14_thinking_blocks_stay_in_the_message_unchanged(provider: Provider) -> None:
    # Claude Sonnet 5.6 always thinks, and its thinking blocks have to be sent back as they came.
    blocks = [{"type": "thinking", "thinking": "", "signature": "sig-abc"}]
    provider.mock = {
        "mock_response": ModelResponse(
            model="claude-sonnet-5-6",
            choices=[
                {
                    "index": 0,
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "thinking_blocks": blocks,
                        "tool_calls": [
                            {
                                "id": "call_9",
                                "type": "function",
                                "function": {"name": "shots", "arguments": "{}"},
                            }
                        ],
                    },
                }
            ],
            usage={"prompt_tokens": 321, "completion_tokens": 45, "total_tokens": 366},
        )
    }

    response = await make_client().complete(call(tools=TOOLS))

    assert response.message["thinking_blocks"] == blocks
    assert response.finish_reason == "tool_calls"
    assert (response.input_tokens, response.output_tokens) == (321, 45)
    assert response.tool_calls == (ToolCall(id="call_9", name="shots", arguments="{}"),)


@pytest.mark.parametrize(
    ("mock", "kind"),
    [
        ("litellm.RateLimitError", "rate_limited"),
        ("litellm.InternalServerError", "server_error"),
        ("litellm.ContextWindowExceededError", "bad_request"),
        (litellm.BadRequestError("bad", model="m", llm_provider="anthropic"), "bad_request"),
        (litellm.AuthenticationError("no", llm_provider="anthropic", model="m"), "auth"),
        (
            litellm.PermissionDeniedError(
                "no", llm_provider="anthropic", model="m", response=http_error(403)
            ),
            "auth",
        ),
        (litellm.APIConnectionError("down", llm_provider="anthropic", model="m"), "connection"),
        (
            litellm.ServiceUnavailableError("503", llm_provider="anthropic", model="m"),
            "server_error",
        ),
        (RuntimeError("something nobody expected"), "server_error"),
        (
            litellm.NotFoundError("no such model", model="m", llm_provider="anthropic"),
            "not_found",
        ),
        (api_error(404), "not_found"),
        (api_error(504), "server_error"),
        (
            litellm.UnprocessableEntityError(
                "422", model="m", llm_provider="anthropic", response=http_error(422)
            ),
            "bad_request",
        ),
        (litellm.PaymentRequiredError("pay", model="m", llm_provider="anthropic"), "auth"),
        (api_error(402), "auth"),
        (api_error(403), "auth"),
        (api_error(408), "timeout"),
        (api_error(409), "bad_request"),
        (api_error(413), "bad_request"),
        (api_error(429), "rate_limited"),
        (api_error(500), "server_error"),
        (api_error(529), "server_error"),
    ],
    ids=lambda value: (
        value
        if isinstance(value, str)
        else f"{type(value).__name__}-{getattr(value, 'status_code', '')}"
    ),
)
async def test_gw14_every_provider_error_becomes_one_of_the_gateways_error_kinds(
    provider: Provider, mock: object, kind: str
) -> None:
    provider.mock = {"mock_response": mock}

    with pytest.raises(ProviderError) as caught:
        await make_client().complete(call())

    assert caught.value.kind == kind


async def test_gw14_a_timeout_of_litellm_is_reported_as_a_timeout(provider: Provider) -> None:
    provider.mock = {"mock_response": "late", "mock_timeout": True}

    with pytest.raises(ProviderError) as caught:
        await make_client().complete(call(timeout=0.05))

    assert caught.value.kind == "timeout"


async def test_gw14_the_api_key_does_not_appear_in_errors_or_in_the_adapters_text_form(
    provider: Provider,
) -> None:
    provider.mock = {
        "mock_response": litellm.AuthenticationError(
            f"invalid x-api-key {KEY}", llm_provider="anthropic", model="m"
        )
    }
    client = make_client()

    with pytest.raises(ProviderError) as caught:
        await client.complete(call())

    assert caught.value.kind == "auth"
    assert KEY not in str(caught.value)
    assert KEY not in repr(caught.value)
    assert KEY not in repr(client)
    assert KEY not in str(vars(client))


async def test_gw14_without_an_api_key_the_provider_is_not_called_at_all(
    provider: Provider,
) -> None:
    with pytest.raises(ProviderError) as caught:
        await make_client(key=None).complete(call())

    assert caught.value.kind == "auth"
    assert provider.seen == []


async def test_gw14_the_local_model_gets_no_api_key_and_needs_no_network(
    provider: Provider,
) -> None:
    provider.mock = {"mock_response": "from local"}

    response = await make_client(key=None).complete(call(LOCAL))

    (sent,) = provider.seen
    assert sent["model"] == LOCAL
    assert sent["api_base"] == "http://localhost:11434"
    assert sent.get("api_key") is None
    assert response.text == "from local"
    # The ``no_network`` fixture fails this test if LiteLLM asked Ollama about the model.


async def test_gw14_a_stream_delivers_the_pieces_and_then_the_whole_answer(
    provider: Provider,
) -> None:
    provider.mock = {"mock_response": "PPDA was 9.4 in this match."}

    texts, final = await read(make_client().stream(call()))

    assert len(texts) > 1
    assert "".join(texts) == "PPDA was 9.4 in this match."
    assert final is not None
    assert final.text == "PPDA was 9.4 in this match."
    assert final.input_tokens is not None
    assert final.output_tokens is not None
    (sent,) = provider.seen
    assert sent["stream"] is True
    assert sent["stream_options"] == {"include_usage": True}
    assert sent["num_retries"] == 0


async def test_gw14_a_streamed_tool_call_is_rebuilt_from_its_pieces(provider: Provider) -> None:
    provider.mock = {
        "mock_response": ModelResponse(
            model="claude-sonnet-5-6",
            choices=[
                {
                    "index": 0,
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call_9",
                                "type": "function",
                                "function": {"name": "shots", "arguments": "{}"},
                            }
                        ],
                    },
                }
            ],
            usage={"prompt_tokens": 321, "completion_tokens": 45, "total_tokens": 366},
        )
    }

    texts, final = await read(make_client().stream(call(tools=TOOLS)))

    assert not any(texts)  # pieces arrive, but none of them carries text
    assert final.tool_calls == (ToolCall(id="call_9", name="shots", arguments="{}"),)
    assert (final.input_tokens, final.output_tokens) == (321, 45)


async def test_gw14_an_error_in_the_middle_of_a_stream_becomes_a_provider_error(
    provider: Provider,
) -> None:
    provider.events = [START, *TEXT[:2], OVERLOADED]
    texts: list[str] = []

    async def collect() -> None:
        async for chunk in make_client().stream(call()):
            texts.append(chunk.text)

    with pytest.raises(ProviderError) as caught:
        await collect()

    assert "PPDA was 9.4." in texts  # this piece had been delivered when the error came
    assert caught.value.kind == "server_error"


async def test_gw14_a_stream_that_is_cut_off_is_an_error_and_not_a_short_answer(
    provider: Provider,
) -> None:
    provider.events = [START, *TEXT[:2]]  # the connection ends without the closing events

    with pytest.raises(ProviderError):
        await read(make_client().stream(call()))


async def test_gw14_pieces_without_text_are_passed_on_as_signs_of_life(
    provider: Provider,
) -> None:
    # Claude thinks before it writes. The gateway's time limit is a wait for the next
    # piece, so it has to see that the provider is sending, whatever it sends.
    provider.events = [START, *THINKING, *TEXT, *ending("end_turn")]

    texts, final = await read(make_client().stream(call()))

    assert [text for text in texts if text] == ["PPDA was 9.4."]
    assert texts.index("PPDA was 9.4.") >= 2  # the pieces of thinking came first, without text
    assert final is not None
    assert final.message["thinking_blocks"] == [
        {"type": "thinking", "thinking": "first second", "signature": "SIG"}
    ]
    assert (final.input_tokens, final.output_tokens) == (30, 40)


async def test_gw14_a_streamed_tool_call_shows_signs_of_life_and_arrives_whole(
    provider: Provider,
) -> None:
    provider.events = [START, *TOOL_CALL, *ending("tool_use")]

    texts, final = await read(make_client().stream(call(tools=TOOLS)))

    assert len(texts) >= 2
    assert not any(texts)  # a tool call has no text at all
    assert final is not None
    assert final.tool_calls == (
        ToolCall(id="toolu_1", name="shots", arguments='{"match_id": "m-1"}'),
    )
    assert final.finish_reason == "tool_calls"


@pytest.mark.parametrize(
    ("provider_name", "status", "body", "kind"),
    [
        # An answer that arrives at once: it is retried, unlike a call that used up its time.
        ("anthropic", 504, anthropic_error("timeout_error", "Gateway timeout"), "server_error"),
        ("anthropic", 529, anthropic_error("overloaded_error", "Overloaded"), "server_error"),
        ("anthropic", 400, anthropic_error("invalid_request_error", "bad field"), "bad_request"),
        # The model id is wrong or retired, or the local model was never pulled.
        ("anthropic", 404, anthropic_error("not_found_error", "model: claude-x"), "not_found"),
        ("ollama_chat", 404, '{"error":"model \'llama3.1:8b\' not found"}', "not_found"),
    ],
)
async def test_gw14_http_answers_of_the_providers_as_litellm_reports_them(
    provider: Provider, provider_name: str, status: int, body: str, kind: str
) -> None:
    provider.mock = {"mock_response": as_litellm_maps_it(provider_name, status, body)}

    with pytest.raises(ProviderError) as caught:
        await make_client().complete(call())

    assert caught.value.kind == kind


@pytest.mark.parametrize("status", [429, 500, 503, 529])
async def test_gw14_an_error_answer_keeps_the_status_the_provider_sent(
    provider: Provider, status: int
) -> None:
    # LiteLLM turns 529 into 500; the original decides whether a call is charged.
    body = anthropic_error("api_error", "x")
    provider.mock = {"mock_response": as_litellm_maps_it("anthropic", status, body)}

    with pytest.raises(ProviderError) as caught:
        await make_client().complete(call())

    assert caught.value.http_status == status


@pytest.mark.parametrize(
    "error",
    [
        # LiteLLM gives these a status 500 of its own. No answer of the provider arrived.
        litellm.APIConnectionError("down", llm_provider="anthropic", model="m"),
        litellm.InternalServerError("made up", llm_provider="anthropic", model="m"),
    ],
    ids=["connection", "made up"],
)
async def test_gw14_without_an_error_answer_there_is_no_status(
    provider: Provider, error: Exception
) -> None:
    provider.mock = {"mock_response": error}

    with pytest.raises(ProviderError) as caught:
        await make_client().complete(call())

    assert caught.value.http_status is None


async def test_gw14_an_error_before_a_stream_starts_keeps_its_kind(provider: Provider) -> None:
    provider.mock = {"mock_response": "litellm.RateLimitError"}

    with pytest.raises(ProviderError) as caught:
        await read(make_client().stream(call()))

    assert caught.value.kind == "rate_limited"


async def test_gw14_a_key_in_an_error_text_is_removed_whatever_it_looks_like(
    provider: Provider,
) -> None:
    own_key = "plain-looking-key-0123456789"  # no recognisable prefix
    foreign_key = "sk-proj-AbCdEf0123456789"  # not the configured key
    provider.mock = {
        "mock_response": litellm.AuthenticationError(
            f"rejected {own_key} and {foreign_key}", llm_provider="anthropic", model="m"
        )
    }

    with pytest.raises(ProviderError) as caught:
        await make_client(key=own_key).complete(call())

    assert own_key not in str(caught.value)
    assert foreign_key not in str(caught.value)
    assert "AuthenticationError" in str(caught.value)


async def test_gw14_the_error_of_the_library_is_not_attached_to_the_gateways_error(
    provider: Provider,
) -> None:
    # LiteLLM's exception can carry the request with its headers; nothing of it travels on.
    provider.mock = {"mock_response": "litellm.RateLimitError"}
    client = make_client()

    with pytest.raises(ProviderError) as plain:
        await client.complete(call())
    with pytest.raises(ProviderError) as streamed:
        await read(client.stream(call()))

    for caught in (plain, streamed):
        assert caught.value.__cause__ is None
        assert caught.value.__context__ is None


async def test_gw14_an_answer_without_text_is_an_empty_text(provider: Provider) -> None:
    tool_call = {"id": "call_9", "type": "function", "function": {"name": "shots", "arguments": ""}}
    provider.mock = {
        "mock_response": answer({"role": "assistant", "content": None, "tool_calls": [tool_call]})
    }

    response = await make_client().complete(call(tools=TOOLS))

    assert response.text == ""
    # A tool call without arguments is an empty JSON object, so that it always parses.
    assert response.tool_calls == (ToolCall(id="call_9", name="shots", arguments="{}"),)
    assert "function_call" not in response.message


async def test_gw14_the_librarys_stream_is_closed_when_the_caller_stops_reading(
    provider: Provider,
) -> None:
    provider.mock = {"mock_response": "PPDA was 9.4 in this match."}

    stream = make_client().stream(call())
    await anext(stream)
    assert provider.closed == 0
    await stream.aclose()

    # LiteLLM closes a stream by itself only when it was read to the end.
    assert provider.closed == 1


async def test_gw14_the_library_logs_no_message_text_even_at_debug_level(
    provider: Provider, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    import logging

    client = make_client()

    with caplog.at_level(logging.DEBUG):  # somebody debugs the service with the root logger
        await client.complete(call())

    printed = capsys.readouterr()
    for text in (caplog.text, printed.out, printed.err):
        assert "PPDA" not in text  # neither the question nor the answer


async def test_gw14_only_the_start_of_the_first_line_of_a_provider_message_is_kept(
    provider: Provider,
) -> None:
    message = "first line " + "x" * 500 + "\nsecond line with a quoted request"
    provider.mock = {
        "mock_response": litellm.APIError(
            status_code=500, message=message, llm_provider="anthropic", model="m"
        )
    }

    with pytest.raises(ProviderError) as caught:
        await make_client().complete(call())

    text = str(caught.value)
    assert "second line" not in text
    assert len(text) <= len("APIError: ") + 200


async def test_gw14_a_plain_call_does_not_ask_for_a_stream(provider: Provider) -> None:
    await make_client().complete(call())

    (sent,) = provider.seen
    assert not sent.get("stream")
    assert "stream_options" not in sent


async def test_gw14_a_gateway_built_from_the_settings_uses_their_key_and_their_database(
    provider: Provider, tmp_path: Any
) -> None:
    database = tmp_path / "usage.sqlite3"
    settings = Settings(_env_file=None, ANTHROPIC_API_KEY=KEY, TACTICLENS_USAGE_DB=database)

    result = await build_gateway(settings).complete(ask())

    assert provider.seen[0]["api_key"] == KEY
    (row,) = await SqliteUsageStore(database).list_records()
    assert row.request_id == result.request_id


def test_gw14_registering_the_local_model_logs_no_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # A warning at every start of the service would teach people to ignore warnings.
    caplog.set_level(logging.WARNING)

    make_client()

    assert [record.getMessage() for record in caplog.records] == []


async def test_ob08_the_library_writes_nothing_beside_the_log_of_the_service(
    provider: Provider, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # What the library does by itself: help texts in colour, and handlers of its own.
    monkeypatch.setattr(litellm, "suppress_debug_info", False)
    own = logging.getLogger("LiteLLM")
    monkeypatch.setattr(own, "handlers", [logging.StreamHandler()])
    provider.mock = {"mock_response": Exception("the provider is down")}

    client = make_client()
    with pytest.raises(ProviderError):
        await client.complete(call())
    own.warning("a warning of the library")

    # One line for each warning, from the log of the service and in its format.
    written = capfd.readouterr()
    assert written.out == ""
    assert "LiteLLM" not in written.err
    assert own.handlers == []
    assert own.propagate
