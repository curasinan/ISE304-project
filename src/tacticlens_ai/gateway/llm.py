"""What the gateway asks of a model provider, without naming one.

``LLMClient`` is the seam between the gateway's own logic (retry, fallback, cost,
quota) and the library that talks to the providers. The LiteLLM implementation is
in ``client.py``; the unit tests use a scripted stand-in.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal, Protocol

ErrorKind = Literal[
    "timeout",  # no answer within the time limit (or HTTP 408)
    "rate_limited",  # HTTP 429 from the provider
    "server_error",  # HTTP 5xx, or an error nobody expected
    "connection",  # the provider could not be reached
    "auth",  # HTTP 401, 402 or 403: the provider does not accept the account
    "not_found",  # HTTP 404: the provider does not know the model (wrong id, never pulled)
    "bad_request",  # any other HTTP 4xx: the provider rejects the request itself
    "incomplete",  # a stream ended without its final message
]


class ProviderError(Exception):
    """A model call failed. ``kind`` decides whether it is retried or sent elsewhere.

    ``http_status`` is set when the provider answered with an error. Without it nobody
    knows how far the call got, and whether it is charged.
    """

    def __init__(
        self, kind: ErrorKind, message: str = "", *, http_status: int | None = None
    ) -> None:
        super().__init__(message or kind)
        self.kind: ErrorKind = kind
        self.http_status = http_status


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON text exactly as the model wrote it; it may be invalid


@dataclass(frozen=True)
class ModelCall:
    """One call to one model. Messages and tools are in the OpenAI chat format."""

    model: str
    api_base: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] | None
    max_tokens: int
    timeout: float


@dataclass(frozen=True)
class RawResponse:
    text: str
    tool_calls: tuple[ToolCall, ...]
    # The assistant message as plain data. To continue a conversation it is appended
    # unchanged: it can carry thinking blocks that the provider wants back as they were.
    message: dict[str, Any]
    finish_reason: str
    input_tokens: int | None  # None when the provider reported no usage
    output_tokens: int | None


@dataclass(frozen=True)
class StreamChunk:
    """A piece of streamed text, or (last) the complete response.

    The text may be empty: the provider sent something that is not text (thinking, the
    arguments of a tool call). Such a piece only shows that the provider is alive.
    """

    text: str = ""
    final: RawResponse | None = None


class LLMClient(Protocol):
    async def complete(self, call: ModelCall) -> RawResponse:
        """Make one call. Raise ``ProviderError`` on any failure; never retry."""

    def stream(self, call: ModelCall) -> AsyncIterator[StreamChunk]:
        """Yield pieces of text, then one chunk with ``final`` set."""
