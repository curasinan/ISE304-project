"""The LiteLLM adapter, run against the real LiteLLM library with a mocked provider (GW-14).

``litellm.acompletion`` is the real function. The fixture only adds LiteLLM's own
``mock_response`` argument to the call, so that no request leaves the machine, and
writes down the arguments the adapter passed.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import litellm
import pytest
from litellm import ModelResponse
from pydantic import SecretStr

from support.fake_llm import LOCAL, PRIMARY
from support.gateway_factory import config_data
from tacticlens_ai.gateway import GatewayConfig
from tacticlens_ai.gateway.client import LiteLLMClient
from tacticlens_ai.gateway.llm import ModelCall, ProviderError, RawResponse, ToolCall

KEY = "sk-ant-unit-test-0000-not-a-real-key"
MESSAGES = [{"role": "user", "content": "What was our PPDA in this match?"}]
TOOLS = [{"type": "function", "function": {"name": "shots", "parameters": {"type": "object"}}}]


class Provider:
    """What the mocked provider does, and what the adapter asked LiteLLM for."""

    def __init__(self) -> None:
        self.mock: dict[str, Any] = {"mock_response": "PPDA was 9.4."}
        self.seen: list[dict[str, Any]] = []
        self.closed = 0  # LiteLLM streams that the adapter closed


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Provider:
    provider = Provider()
    real_acompletion = litellm.acompletion

    async def acompletion(**kwargs: Any) -> Any:
        provider.seen.append(kwargs)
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
            "bad_request",
        ),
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

    assert texts == []
    assert final.tool_calls == (ToolCall(id="call_9", name="shots", arguments="{}"),)
    assert (final.input_tokens, final.output_tokens) == (321, 45)


async def test_gw14_an_error_in_the_middle_of_a_stream_becomes_a_provider_error(
    provider: Provider,
) -> None:
    provider.mock = {"mock_response": "Exception: mock_streaming_error"}

    with pytest.raises(ProviderError) as caught:
        await read(make_client().stream(call()))

    assert caught.value.kind == "server_error"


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


async def test_gw14_a_stream_never_delivers_an_empty_piece(provider: Provider) -> None:
    provider.mock = {"mock_response": "PPDA was 9.4 in this match."}

    texts, _ = await read(make_client().stream(call()))

    assert texts
    assert all(texts)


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
