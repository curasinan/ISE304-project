"""A scripted stand-in for the model provider, used by the gateway unit tests.

It implements the ``LLMClient`` interface of the gateway. A test writes down, per
model, what the provider does on each call: answer, fail in a given way, never
answer, or stream some text and then stop. Nothing here talks to a network.
"""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from tacticlens_ai.gateway.llm import (
    ErrorKind,
    ModelCall,
    ProviderError,
    RawResponse,
    StreamChunk,
    ToolCall,
)

PRIMARY = "anthropic/claude-sonnet-5-6"
CHEAP = "anthropic/claude-haiku-5-5"
LOCAL = "ollama_chat/llama3.1:8b"


HANG_SECONDS = 30.0  # how long a provider that 'never answers' really waits


@dataclass(frozen=True)
class Reply:
    """The provider answers."""

    text: str = "answer"
    input_tokens: int | None = 100
    output_tokens: int | None = 50
    tool_calls: tuple[ToolCall, ...] = ()
    delay: float = 0.0
    finish_reason: str = "stop"
    # Further fields of the assistant message, as a provider adds them (thinking blocks).
    extra: tuple[tuple[str, object], ...] = ()


@dataclass(frozen=True)
class Fail:
    """The provider call ends with an error of this kind."""

    kind: ErrorKind
    delay: float = 0.0


@dataclass(frozen=True)
class Hang:
    """The provider never answers (see ``HANG_SECONDS``)."""


@dataclass(frozen=True)
class Crash:
    """The client itself breaks with an error that is not a provider error (a bug)."""

    error: Exception


@dataclass(frozen=True)
class Stream:
    """The provider streams these pieces of text and then does what ``then`` says.

    ``then=None`` means that the stream simply ends without a final message.
    """

    deltas: tuple[str, ...]
    then: Reply | Fail | Hang | Crash | None = field(default_factory=Reply)


Step = Reply | Fail | Hang | Crash | Stream


class FakeLLMClient:
    """Plays a script: ``{model: [step, step, ...]}`` or ``{model: step}`` (repeated)."""

    def __init__(self, script: dict[str, Step | list[Step]] | None = None) -> None:
        self._script = {
            model: list(steps) if isinstance(steps, list) else steps
            for model, steps in (script or {}).items()
        }
        self.calls: list[ModelCall] = []
        self.open_streams = 0  # provider streams that were started and not yet closed
        # Every stream stays referenced here, so the garbage collector never closes one:
        # only the reader can, as with a network connection that has to be given back.
        self._streams: list[AsyncIterator[StreamChunk]] = []

    def calls_to(self, model: str) -> list[ModelCall]:
        return [call for call in self.calls if call.model == model]

    def _next_step(self, call: ModelCall) -> Step:
        self.calls.append(call)
        planned = self._script.get(call.model)
        if isinstance(planned, list):
            return planned.pop(0) if planned else Reply()
        return planned if planned is not None else Reply()

    async def complete(self, call: ModelCall) -> RawResponse:
        step = self._next_step(call)
        if isinstance(step, Stream):
            raise AssertionError("the script has a stream where a plain call was made")
        return await self._finish(step, call, text=None)

    def stream(self, call: ModelCall) -> AsyncIterator[StreamChunk]:
        stream = self._stream(call)
        self._streams.append(stream)
        return stream

    async def _stream(self, call: ModelCall) -> AsyncIterator[StreamChunk]:
        step = self._next_step(call)
        if not isinstance(step, Stream):
            step = (
                Stream(deltas=(step.text,), then=step)
                if isinstance(step, Reply)
                else Stream((), step)
            )
        self.open_streams += 1
        try:
            for delta in step.deltas:
                await asyncio.sleep(0)
                yield StreamChunk(text=delta)
            if step.then is None:
                return
            final = await self._finish(step.then, call, text="".join(step.deltas))
            yield StreamChunk(final=final)
        finally:
            self.open_streams -= 1

    async def _finish(
        self, step: Reply | Fail | Hang | Crash, call: ModelCall, text: str | None
    ) -> RawResponse:
        if isinstance(step, Hang):
            # Far beyond every time limit a test configures. If the gateway does not cut
            # the call off, the test fails here instead of blocking the whole run.
            await asyncio.sleep(HANG_SECONDS)
            raise AssertionError("the gateway did not cut off a call that hangs")
        if isinstance(step, Crash):
            raise step.error
        if step.delay:
            await asyncio.sleep(step.delay)
        if isinstance(step, Fail):
            # Real providers quote the request in their error messages. Whatever handles
            # this error must not pass that text on to a log or to a caller.
            quoted = call.messages[-1].get("content")
            raise ProviderError(step.kind, f"simulated provider failure: {step.kind} in {quoted!r}")
        content = step.text if text is None else text
        message: dict = {"role": "assistant", "content": content}
        if step.tool_calls:
            message["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments},
                }
                for call in step.tool_calls
            ]
        message.update(dict(step.extra))
        return RawResponse(
            text=content,
            tool_calls=step.tool_calls,
            message=message,
            finish_reason=step.finish_reason,
            input_tokens=step.input_tokens,
            output_tokens=step.output_tokens,
        )
