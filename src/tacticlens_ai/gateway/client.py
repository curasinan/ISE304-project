"""The LiteLLM adapter: the only module of this project that imports ``litellm``.

LiteLLM is used as a library and makes exactly one call per request. Retries,
time limits, the fallback decision, cost and quota are the gateway's own code:
LiteLLM's ready-made ``fallbacks`` also falls back on a rejected request or a bad
key, and its ``num_retries`` silently does nothing without an extra package.
"""

import logging
import re
from collections.abc import AsyncIterator
from typing import Any

import litellm
from litellm.litellm_core_utils.exception_mapping_utils import provider_origin_status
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
_LITELLM_LOGGERS = ("LiteLLM", "LiteLLM Router", "LiteLLM Proxy")


class LiteLLMClient:
    def __init__(self, config: GatewayConfig, *, anthropic_api_key: SecretStr | None) -> None:
        self._anthropic_api_key = anthropic_api_key
        # At DEBUG level LiteLLM logs whole requests and answers. Its loggers have no level
        # of their own, so a service that is debugged through the root logger would write
        # message text to its log, which this layer promises never to do.
        for name in _LITELLM_LOGGERS:
            library = logging.getLogger(name)
            library.setLevel(logging.WARNING)
            # They also have a handler of their own, which writes every line a second time
            # and not in the format of the service.
            library.handlers.clear()
        # Otherwise it prints a few lines about where to get help for every failed call.
        litellm.suppress_debug_info = True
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
                            # Named so that LiteLLM does not warn about prices it would guess.
                            "cache_read_input_token_cost": 0.0,
                            "cache_creation_input_token_cost": 0.0,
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
            return _translate(await litellm.acompletion(**arguments))
        except Exception as error:
            failure = self._provider_error(error)
        # Raised outside the handler: LiteLLM's exception can hold the request with its
        # headers, and must not stay attached to the error that travels on.
        raise failure

    async def stream(self, call: ModelCall) -> AsyncIterator[StreamChunk]:
        arguments = self._arguments(call, stream=True)
        chunks = []
        response = None
        failure: ProviderError | None = None
        try:
            response = await litellm.acompletion(**arguments)
            async for chunk in response:
                chunks.append(chunk)
                # Every chunk is passed on, also one without text (thinking, the arguments
                # of a tool call, the token counts at the end, which have no choices): the
                # gateway's time limit is a wait for the next sign of life.
                text = chunk.choices[0].delta.content if chunk.choices else None
                yield StreamChunk(text=text or "")
            if not chunks:
                return
            final = _translate(litellm.stream_chunk_builder(chunks, messages=call.messages))
        except Exception as error:
            failure = self._provider_error(error)
        finally:
            close = getattr(response, "aclose", None)
            if close is not None:
                await close()
        if failure is not None:
            raise failure  # outside the handler, for the same reason as in complete()
        yield StreamChunk(final=final)

    def _provider_error(self, error: Exception) -> ProviderError:
        text = _KEY_PATTERN.sub("[redacted]", str(error))
        if self._anthropic_api_key is not None:
            text = text.replace(self._anthropic_api_key.get_secret_value(), "[redacted]")
        first_line = text.strip().splitlines()[0][:200] if text.strip() else ""
        return ProviderError(
            _kind(error),
            f"{type(error).__name__}: {first_line}",
            # The status the provider sent. ``error.status_code`` can be made up by LiteLLM.
            http_status=provider_origin_status(error),
        )


def _kind(error: Exception) -> ErrorKind:
    """Decide by HTTP status: every LiteLLM error class carries one, and so does an error
    that LiteLLM knows only as a status (``litellm.APIError``)."""
    if isinstance(error, litellm.APIConnectionError):
        return "connection"  # LiteLLM reports a failed connection as HTTP 500
    status = getattr(error, "status_code", None)
    if status == 408:
        return "timeout"
    if status == 429:
        return "rate_limited"
    if status in (401, 402, 403):
        return "auth"
    if status == 404:
        return "not_found"  # the model, not the request: a wrong id, or a model never pulled
    if isinstance(status, int) and 400 <= status < 500:
        return "bad_request"  # the request itself is refused: sending it again cannot help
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
