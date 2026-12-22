"""The LiteLLM adapter: the only module of this project that imports ``litellm``.

LiteLLM is used as a library and makes exactly one call per request. Retries,
time limits, the fallback decision, cost and quota are the gateway's own code:
LiteLLM's ready-made ``fallbacks`` also falls back on a rejected request or a bad
key, and its ``num_retries`` silently does nothing without an extra package.
"""

import re
from collections.abc import AsyncIterator
from typing import Any

import litellm
from pydantic import SecretStr

from tacticlens_ai.gateway.config import GatewayConfig
from tacticlens_ai.gateway.llm import (
    ErrorKind,
    ModelCall,
    ProviderError,
    RawResponse,
    StreamChunk,
    ToolCall,
)

_KEY_PATTERN = re.compile(r"sk-[A-Za-z0-9_\-]{8,}")
_ANTHROPIC = "anthropic/"


class LiteLLMClient:
    def __init__(self, config: GatewayConfig, *, anthropic_api_key: SecretStr | None) -> None:
        self._anthropic_api_key = anthropic_api_key
        for model in config.models.values():
            if model.free:
                # A local model that LiteLLM does not know: without this entry LiteLLM asks
                # the Ollama server about the model on every call.
                litellm.register_model(
                    {
                        model.litellm_model: {
                            "litellm_provider": model.litellm_model.partition("/")[0],
                            "mode": "chat",
                            "input_cost_per_token": 0.0,
                            "output_cost_per_token": 0.0,
                            "supports_function_calling": True,
                        }
                    }
                )

    def _arguments(self, call: ModelCall, *, stream: bool) -> dict[str, Any]:
        arguments: dict[str, Any] = {
            "model": call.model,
            "messages": call.messages,
            # Always explicit: without it LiteLLM allows the model its maximum output.
            "max_tokens": call.max_tokens,
            "timeout": call.timeout,
            # Always explicit: the address must not come from the environment of the process.
            "api_base": call.api_base,
            "num_retries": 0,
            "stream": stream,
        }
        if call.tools:
            arguments["tools"] = call.tools
        if stream:
            arguments["stream_options"] = {"include_usage": True}
        if call.model.startswith(_ANTHROPIC):
            if self._anthropic_api_key is None:
                raise ProviderError("auth", "no API key is configured for the provider")
            arguments["api_key"] = self._anthropic_api_key.get_secret_value()
        return arguments

    async def complete(self, call: ModelCall) -> RawResponse:
        arguments = self._arguments(call, stream=False)
        try:
            response = await litellm.acompletion(**arguments)
            return _translate(response)
        except Exception as error:
            raise self._provider_error(error) from None

    async def stream(self, call: ModelCall) -> AsyncIterator[StreamChunk]:
        arguments = self._arguments(call, stream=True)
        chunks = []
        response = None
        try:
            response = await litellm.acompletion(**arguments)
            async for chunk in response:
                chunks.append(chunk)
                # The last chunk carries the token counts and has no choices.
                text = chunk.choices[0].delta.content if chunk.choices else None
                if text:
                    yield StreamChunk(text=text)
            if not chunks:
                return
            final = _translate(litellm.stream_chunk_builder(chunks, messages=call.messages))
        except Exception as error:
            raise self._provider_error(error) from None
        finally:
            close = getattr(response, "aclose", None)
            if close is not None:
                await close()
        yield StreamChunk(final=final)

    def _provider_error(self, error: Exception) -> ProviderError:
        if isinstance(error, ProviderError):
            return error
        text = _KEY_PATTERN.sub("[redacted]", str(error))
        if self._anthropic_api_key is not None:
            text = text.replace(self._anthropic_api_key.get_secret_value(), "[redacted]")
        first_line = text.strip().splitlines()[0][:200] if text.strip() else ""
        return ProviderError(_kind(error), f"{type(error).__name__}: {first_line}")


def _kind(error: Exception) -> ErrorKind:
    status = getattr(error, "status_code", None)
    if isinstance(error, litellm.Timeout):
        return "timeout"
    if isinstance(error, litellm.RateLimitError):
        return "rate_limited"
    if isinstance(error, litellm.AuthenticationError | litellm.PermissionDeniedError) or status in (
        401,
        402,
        403,
    ):
        return "auth"
    if isinstance(
        error, litellm.BadRequestError | litellm.NotFoundError | litellm.UnprocessableEntityError
    ):
        return "bad_request"
    if isinstance(error, litellm.APIConnectionError):
        return "connection"
    # HTTP 5xx, and anything nobody expected: the local model can still answer.
    return "server_error"


def _translate(response: Any) -> RawResponse:
    choice = response.choices[0]
    message = choice.message
    usage = getattr(response, "usage", None)
    return RawResponse(
        text=message.content or "",
        tool_calls=tuple(
            ToolCall(id=call.id, name=call.function.name, arguments=call.function.arguments or "{}")
            for call in (message.tool_calls or ())
        ),
        message=message.model_dump(exclude_none=True),
        finish_reason=choice.finish_reason or "stop",
        input_tokens=getattr(usage, "prompt_tokens", None),
        output_tokens=getattr(usage, "completion_tokens", None),
    )
