"""Every model call of an evaluation run goes through here (EV-07).

The gateway's quota is an estimate per question and works for a whole month. An
evaluation run needs more: a hard limit for one run that holds with retries and with
several questions at once. ``MeteredClient`` sits below the gateway, where every single
attempt passes. Before a call it holds the most that call can cost; the call is made only
when the sum of what was spent, what is held and this amount stays within the cap.

What is spent is counted on the safe side: a call that may have been charged although no
token counts arrived (a timeout, a lost connection, a cancelled call) counts with its
worst case. Only a call the provider answered with an HTTP error counts as free, the same
rule as in the gateway's own accounting.

The same place notes the calls of each question, because the assistant returns only its
final answer and the evaluation also needs the tool results the model has seen.
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from tacticlens_ai.gateway.config import ModelConfig
from tacticlens_ai.gateway.cost import cost_micro_usd
from tacticlens_ai.gateway.llm import (
    LLMClient,
    ModelCall,
    ProviderError,
    RawResponse,
    StreamChunk,
)

# Tokens a provider adds around messages and tool definitions (role marks, the text that
# explains tool use). Anthropic documents a few hundred; this is several times that.
_OVERHEAD_TOKENS = 2000
_REFUSED = frozenset({"rate_limited", "auth", "not_found", "bad_request"})


def worst_case_micro_usd(model: ModelConfig, call: ModelCall) -> int:
    """The most this call can cost: a token is at least one byte of the text sent."""
    sent = json.dumps([call.messages, call.tools], ensure_ascii=False).encode("utf-8")
    return cost_micro_usd(
        model, input_tokens=len(sent) + _OVERHEAD_TOKENS, output_tokens=call.max_tokens
    )


@dataclass
class CallLog:
    """The model calls of one question, in their order."""

    calls: list[tuple[ModelCall, RawResponse]] = field(default_factory=list)  # answered ones
    cost_micro_usd: int = 0  # of all calls, answered or not
    waited_seconds: float = 0.0  # for room under the cap; no user would have waited for that


class MeteredClient:
    """An ``LLMClient`` that makes the calls of another one, within a cost cap."""

    def __init__(
        self, inner: LLMClient, *, models: Iterable[ModelConfig], cap_micro_usd: int
    ) -> None:
        self._inner = inner
        self._models = {model.litellm_model: model for model in models}
        self._cap = cap_micro_usd
        self._held = 0
        self._settled = asyncio.Event()  # set, and replaced, whenever a call has ended
        self._log: ContextVar[CallLog | None] = ContextVar("evaluation_call_log", default=None)
        self.spent_micro_usd = 0
        self.cap_reached = False

    @contextmanager
    def question(self) -> Iterator[CallLog]:
        """Note the calls made inside this block (by this task and those it starts)."""
        log = CallLog()
        token = self._log.set(log)
        try:
            yield log
        finally:
            self._log.reset(token)

    async def complete(self, call: ModelCall) -> RawResponse:
        model = self._models.get(call.model)
        if model is None:
            raise ValueError(f"no price is known for {call.model}")
        most = 0 if model.free else worst_case_micro_usd(model, call)
        await self._hold(most)
        cost = most
        try:
            response = await self._inner.complete(call)
            if response.input_tokens is not None and response.output_tokens is not None:
                cost = 0 if model.free else _cost(model, response)
            log = self._log.get()
            if log is not None:
                log.calls.append((call, response))
            return response
        except ProviderError as error:
            if error.kind in _REFUSED or (error.http_status or 0) >= 500:
                cost = 0
            raise
        finally:
            self._held -= most
            self.spent_micro_usd += cost
            if (log := self._log.get()) is not None:
                log.cost_micro_usd += cost
            self._settled.set()
            self._settled = asyncio.Event()

    async def _hold(self, amount: int) -> None:
        while not self.cap_reached and self.spent_micro_usd + self._held + amount > self._cap:
            if self.spent_micro_usd + amount > self._cap:
                # It will not fit when the calls in flight have ended either. The run can
                # no longer be complete, so nothing more is spent on it.
                self.cap_reached = True
                break
            started = time.monotonic()
            try:
                await self._settled.wait()
            finally:
                if (log := self._log.get()) is not None:
                    log.waited_seconds += time.monotonic() - started
        if self.cap_reached and amount > 0:
            # A kind of error that the gateway does not try again.
            raise ProviderError("bad_request", "the cost cap of the evaluation run is reached")
        self._held += amount

    def stream(self, call: ModelCall) -> AsyncIterator[StreamChunk]:
        raise NotImplementedError("the evaluation asks for whole answers")


def _cost(model: ModelConfig, response: RawResponse) -> int:
    return cost_micro_usd(
        model,
        input_tokens=response.input_tokens or 0,
        output_tokens=response.output_tokens or 0,
    )
