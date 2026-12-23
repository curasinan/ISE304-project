"""The single entry point for every model call of the platform (FR-35).

One call goes through these steps, in this order:

1. the model alias is resolved and the input size is checked;
2. the request is admitted against the monthly quota of its team and against the
   system-wide cap, unless the caller already holds an admission for it;
3. the model is called with a time limit; a failed call is retried a bounded
   number of times or handed to the local model, depending on how it failed;
4. every attempt is written to the usage store with its tokens, cost and latency,
   and reported to the monitoring.

The gateway knows nothing about football or about tools. It never logs or stores
the text of a message. The monitoring gets the messages, because a trace has to show
them (FR-38).
"""

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from tacticlens_ai.gateway.config import GatewayConfig, ModelConfig
from tacticlens_ai.gateway.cost import cost_micro_usd, estimate_tokens
from tacticlens_ai.gateway.errors import (
    AllModelsFailed,
    InputTooLarge,
    ProviderRejected,
    QuotaExceeded,
    UnknownModel,
)
from tacticlens_ai.gateway.llm import LLMClient, ModelCall, ProviderError, RawResponse
from tacticlens_ai.gateway.schemas import (
    Admission,
    LLMRequest,
    LLMResult,
    MonthBudget,
    StreamEvent,
)
from tacticlens_ai.observability.events import (
    CallFinished,
    CallStarted,
    Observer,
    Observers,
    QuotaRefused,
    UsageNotStored,
)
from tacticlens_ai.usage.base import AttemptStatus, Purpose, UsageRecord, UsageStore, month_of

logger = logging.getLogger("tacticlens_ai.gateway")

# Failures that may pass on their own: the same model is tried again, with a wait.
# A timeout is not in this set: the call has already used up its whole time limit.
_RETRIED = frozenset({"rate_limited", "server_error", "connection", "incomplete"})


# Failures that need a person: the name of the alert and what it says.
_ALERTS = {
    # Revoked key, no credit.
    "auth": ("provider_auth_failed", "provider rejects the account"),
    # A wrong or retired model id in the configuration, or a local model that was never pulled.
    "not_found": ("provider_model_missing", "provider does not know the model"),
}


def _utc_now() -> datetime:
    return datetime.now(UTC)


def input_chars(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None) -> int:
    """Characters the model has to read: every field of every message, and the tool definitions.

    Every field, because a model's own answer goes back with more than its text: tool
    calls, and for Claude the thinking blocks with their signatures. LiteLLM repeats
    the thinking in two more fields, which are not sent again next to the blocks.
    """
    total = 0
    for message in messages:
        has_blocks = bool(message.get("thinking_blocks"))
        for name, value in message.items():
            if name == "role" or value is None:
                continue
            if has_blocks and name == "reasoning_content":
                continue
            if has_blocks and name == "provider_specific_fields" and isinstance(value, dict):
                value = {key: part for key, part in value.items() if key != "thinking_blocks"}
            total += (
                len(value) if isinstance(value, str) else len(json.dumps(value, ensure_ascii=False))
            )
    if tools:
        total += len(json.dumps(tools, ensure_ascii=False))
    return total


@dataclass
class _Attempt:
    """One call to one model: when it started and what it produced."""

    number: int
    model: ModelConfig
    created_at: datetime
    attempt_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    started: float = field(default_factory=time.monotonic)
    response: RawResponse | None = None
    error_kind: str | None = None
    pieces: list[str] = field(default_factory=list)  # streamed text that reached the caller
    answering: bool = False  # a stream delivered something, even if it was not text

    @property
    def output_started(self) -> bool:
        return bool(self.pieces)

    @property
    def output_chars(self) -> int:
        if self.response is not None:
            return len(self.response.text) + sum(len(c.arguments) for c in self.response.tool_calls)
        return sum(len(piece) for piece in self.pieces)


class Gateway:
    def __init__(
        self,
        *,
        config: GatewayConfig,
        client: LLMClient,
        store: UsageStore,
        clock: Callable[[], datetime] = _utc_now,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        observers: Sequence[Observer] = (),
    ) -> None:
        self._config = config
        self._client = client
        self._store = store
        self._clock = clock
        self._sleep = sleep
        self._observers = Observers(observers)
        # The admissions this gateway issued and has not released yet.
        self._open: dict[int, Admission] = {}

    @property
    def config(self) -> GatewayConfig:
        return self._config

    # --- quota -------------------------------------------------------------------

    async def admit(
        self,
        *,
        team_id: str,
        purpose: Purpose,
        model: str = "primary",
        request_id: str | None = None,
    ) -> Admission:
        """Hold this request's share of the monthly quota, or raise ``QuotaExceeded``.

        A request is admitted when the quota left for the month, less what the
        team's requests in flight hold, covers the estimated cost of one request
        of this purpose on this model. No model is called for a refused request.
        """
        amount = self._estimate(purpose, model)
        now = self._clock()
        decision = await self._store.reserve(
            team_id=team_id,
            month=month_of(now),
            amount_micro_usd=amount,
            default_limit_micro_usd=self._config.quota.default_team_monthly_micro_usd,
            system_limit_micro_usd=self._config.quota.system_monthly_micro_usd,
            now=now,
            ttl_seconds=self._config.quota.reservation_ttl_seconds,
        )
        if not decision.granted:
            scope = decision.scope or "team"
            self._observers.quota_refused(QuotaRefused(purpose=purpose, scope=scope))
            raise QuotaExceeded(
                team_id=team_id,
                scope=scope,
                month=month_of(now),
                limit_micro_usd=decision.limit_micro_usd,
                remaining_micro_usd=decision.remaining_micro_usd,
            )
        admission = Admission(
            team_id=team_id,
            purpose=purpose,
            request_id=request_id or str(uuid.uuid4()),
            reservation_id=decision.reservation_id,
            held_micro_usd=amount,
        )
        self._open[id(admission)] = admission
        return admission

    async def release(self, admission: Admission) -> None:
        """Give the held amount back. Never raises: a hold that stays runs out by itself."""
        self._open.pop(id(admission), None)
        if admission.reservation_id is None or admission.unrecorded:
            return
        try:
            await self._store.release(admission.reservation_id)
        except Exception as error:
            logger.warning(
                "held amount not given back (%s): request=%s; it runs out by itself",
                type(error).__name__,
                admission.request_id,
                extra={"request_id": admission.request_id},
            )

    async def month_budget(self) -> MonthBudget:
        """The recorded spend of all teams in this month and the limit it is checked against.

        Raises what the usage store raises when it cannot be read or written: no request can
        be admitted then either.
        """
        await self._store.check()
        month = month_of(self._clock())
        return MonthBudget(
            month=month,
            spent_micro_usd=await self._store.total_month_spend(month),
            limit_micro_usd=self._config.quota.system_monthly_micro_usd,
        )

    def _estimate(self, purpose: Purpose, alias: str) -> int:
        """What one request of this purpose is expected to cost on this model, in micro-USD."""
        tokens = self._config.quota.request_estimate_tokens[purpose]
        return cost_micro_usd(
            self._model(alias), input_tokens=tokens.input, output_tokens=tokens.output
        )

    def _check(self, admission: Admission, request: LLMRequest) -> None:
        """Refuse an admission that does not cover this request (a mistake of the caller)."""
        if self._open.get(id(admission)) is not admission:
            raise ValueError(
                "the admission is not open: it was released, or this gateway did not issue it"
            )
        if admission.team_id != request.team_id or admission.purpose != request.purpose:
            raise ValueError(
                f"the admission is for team {admission.team_id!r} and purpose "
                f"{admission.purpose!r}, but the request is for team {request.team_id!r} "
                f"and purpose {request.purpose!r}"
            )
        if self._estimate(request.purpose, request.model) > admission.held_micro_usd:
            raise ValueError(
                f"the admission was checked against the quota for a cheaper model and does "
                f"not cover a call to {request.model!r}"
            )

    @asynccontextmanager
    async def admission(
        self,
        *,
        team_id: str,
        purpose: Purpose,
        model: str = "primary",
        request_id: str | None = None,
    ) -> AsyncIterator[Admission]:
        """Admit once for several model calls, for example the steps of one question."""
        admission = await self.admit(
            team_id=team_id, purpose=purpose, model=model, request_id=request_id
        )
        try:
            yield admission
        finally:
            await asyncio.shield(self.release(admission))

    # --- calls -------------------------------------------------------------------

    async def complete(
        self, request: LLMRequest, *, admission: Admission | None = None
    ) -> LLMResult:
        """Call a model and return its answer.

        Raises ``UnknownModel``, ``InputTooLarge`` or ``QuotaExceeded`` before any
        model is called, ``ProviderRejected`` when the provider rejects the request
        itself, and ``AllModelsFailed`` when no model produced an answer.
        """
        result: LLMResult | None = None
        async for event in self._run(request, admission, streaming=False):
            result = event.result
        if result is None:  # pragma: no cover - _run ends with a result or an exception
            raise AllModelsFailed(())
        return result

    def stream(
        self, request: LLMRequest, *, admission: Admission | None = None
    ) -> AsyncIterator[StreamEvent]:
        """Like ``complete``, but the answer arrives in pieces.

        Yields ``delta`` events and then one ``done`` event with the whole result.
        Everything that fails before the first piece behaves as in ``complete``:
        retry, fallback, or an exception from the first ``anext``. Once a piece has
        been delivered, a failure ends the stream with one ``error`` event and
        nothing is retried, because the caller already holds half an answer.

        A caller that stops reading has to close the stream (``aclose``), so that
        the interrupted call is recorded and its share of the quota is given back.
        """
        return self._run(request, admission, streaming=True)

    def _model(self, alias: str) -> ModelConfig:
        try:
            return self._config.models[alias]
        except KeyError:
            raise UnknownModel(alias, list(self._config.models)) from None

    def fallback_for(self, alias: str, purpose: Purpose) -> str | None:
        """Alias of the model that answers a request of this purpose when ``alias`` cannot.

        None when the configuration names no such model or does not allow one for
        this purpose. A caller that sets ``allow_fallback=False`` uses it to start
        its request again on that model itself.
        """
        fallback = self._model(alias).fallback
        if fallback is None or purpose in self._config.fallback.disabled_for_purposes:
            return None
        return fallback

    def provider_model(self, alias: str) -> str:
        """The name a provider uses for the model, e.g. "anthropic/claude-sonnet-5-6"."""
        return self._model(alias).litellm_model

    def _route(self, request: LLMRequest) -> list[tuple[str, ModelConfig]]:
        """The requested model and, where allowed, the model that answers when it cannot."""
        route = [(request.model, self._model(request.model))]
        fallback = self.fallback_for(request.model, request.purpose)
        if fallback is not None and request.allow_fallback:
            route.append((fallback, self._model(fallback)))
        return route

    async def _run(
        self, request: LLMRequest, admission: Admission | None, *, streaming: bool
    ) -> AsyncIterator[StreamEvent]:
        route = self._route(request)
        chars = input_chars(request.messages, request.tools)
        limits = self._config.limits
        if chars > limits.max_input_chars:
            raise InputTooLarge(limit_chars=limits.max_input_chars, actual_chars=chars)
        if admission is not None:
            self._check(admission, request)
        max_tokens = min(
            request.max_tokens or limits.default_max_output_tokens, limits.max_output_tokens
        )

        own_admission = admission is None
        if admission is None:
            admission = await self.admit(
                team_id=request.team_id, purpose=request.purpose, model=request.model
            )
        started = time.monotonic()
        total_cost, any_estimate = 0, False
        failures: list[tuple[str, str]] = []
        try:
            for position, (alias, model) in enumerate(route):
                retries = 0
                while True:
                    call = ModelCall(
                        model=model.litellm_model,
                        api_base=model.api_base,
                        messages=list(request.messages),
                        tools=request.tools,
                        max_tokens=max_tokens,
                        timeout=model.timeout_seconds,
                    )
                    admission.attempts += 1
                    attempt = _Attempt(admission.attempts, model, self._clock())
                    self._observers.call_started(
                        CallStarted(
                            attempt_id=attempt.attempt_id,
                            request_id=admission.request_id,
                            attempt_no=attempt.number,
                            purpose=request.purpose,
                            model=model.litellm_model,
                            max_tokens=max_tokens,
                            messages=call.messages,
                            prompt=request.prompt,
                        )
                    )
                    try:
                        if streaming:
                            async with aclosing(self._stream_call(call, attempt)) as pieces:
                                async for piece in pieces:
                                    yield StreamEvent(type="delta", text=piece)
                        else:
                            async with asyncio.timeout(model.timeout_seconds):
                                attempt.response = await self._client.complete(call)
                    except ProviderError as error:
                        attempt.error_kind = error.kind
                    except TimeoutError:
                        attempt.error_kind = "timeout"
                    except Exception as error:
                        # Not a provider failure but a fault in the client. The call may have
                        # been made all the same: it is recorded and handled like a failed one.
                        # Only the kind of error is logged; its text could quote a message.
                        attempt.error_kind = "server_error"
                        logger.error(
                            "unexpected %s from the model client: model=%s request=%s",
                            type(error).__name__,
                            model.litellm_model,
                            admission.request_id,
                            extra={
                                "model": model.litellm_model,
                                "request_id": admission.request_id,
                            },
                        )
                    except (asyncio.CancelledError, GeneratorExit):
                        # The caller went away. The provider may still charge for the call.
                        # Shielded: a second cancellation must not stop the record half-way.
                        attempt.error_kind = "abandoned"
                        await asyncio.shield(
                            self._record(request, admission, attempt, "interrupted", chars)
                        )
                        raise

                    if attempt.response is not None and attempt.error_kind is None:
                        cost, estimated = await self._record(
                            request, admission, attempt, "ok", chars
                        )
                        response = attempt.response
                        yield StreamEvent(
                            type="done",
                            result=LLMResult(
                                request_id=admission.request_id,
                                text=response.text,
                                message=response.message,
                                tool_calls=response.tool_calls,
                                finish_reason=response.finish_reason,
                                model=alias,
                                provider_model=model.litellm_model,
                                fallback_used=position > 0,
                                input_tokens=response.input_tokens,
                                output_tokens=response.output_tokens,
                                cost_micro_usd=total_cost + cost,
                                cost_estimated=any_estimate or estimated,
                                latency_ms=int((time.monotonic() - started) * 1000),
                            ),
                        )
                        return

                    kind = attempt.error_kind or "server_error"
                    attempt.error_kind = kind
                    self._log_failure(kind, model, attempt.number, admission.request_id)

                    if attempt.output_started:
                        # The caller already holds a part of the answer: no retry, no fallback.
                        await self._record(request, admission, attempt, "interrupted", chars)
                        yield StreamEvent(
                            type="error",
                            code="stream_interrupted",
                            message="The answer was cut off before it was complete.",
                        )
                        return

                    status: AttemptStatus = (
                        "timeout"
                        if kind == "timeout"
                        else "rejected"
                        if kind == "bad_request"
                        else "provider_error"
                    )
                    cost, estimated = await self._record(request, admission, attempt, status, chars)
                    total_cost += cost
                    any_estimate = any_estimate or estimated

                    if kind == "bad_request" and position == 0:
                        # The requested model refuses the request itself: sending it again,
                        # or to the other model, cannot help. (A fallback model that refuses
                        # it is one more failed model, for example a local model that was
                        # never pulled.)
                        raise ProviderRejected(model.litellm_model)
                    if kind in _RETRIED and retries < model.max_retries:
                        await self._sleep(self._config.retry.backoff_seconds[retries])
                        retries += 1
                        continue
                    failures.append((model.litellm_model, kind))
                    break
            raise AllModelsFailed(tuple(failures))
        finally:
            if own_admission:
                await asyncio.shield(self.release(admission))

    async def _record(
        self,
        request: LLMRequest,
        admission: Admission,
        attempt: _Attempt,
        status: AttemptStatus,
        chars: int,
    ) -> tuple[int, bool]:
        """Write one attempt to the usage store. Returns its cost and whether it is an estimate."""
        cost, estimated = self._cost_of(attempt, status, chars)
        response = attempt.response
        row = UsageRecord(
            attempt_id=attempt.attempt_id,
            request_id=admission.request_id,
            attempt_no=attempt.number,
            team_id=request.team_id,
            user_id=request.user_id,
            purpose=request.purpose,
            model=attempt.model.litellm_model,
            input_tokens=response.input_tokens if response else None,
            output_tokens=response.output_tokens if response else None,
            cost_micro_usd=cost,
            cost_estimated=estimated,
            latency_ms=int((time.monotonic() - attempt.started) * 1000),
            status=status,
            error_kind=attempt.error_kind,
            created_at=attempt.created_at,
        )
        self._observers.call_finished(
            CallFinished(record=row, output=response.message if response else None)
        )
        try:
            await self._store.record(row)
        except Exception as error:
            # The model has been called and may have been paid: the answer is still worth
            # delivering. What could not be stored goes to the log, without any message
            # text, and the request keeps its hold on the quota (see ``release``).
            admission.unrecorded = True
            self._observers.usage_not_stored(UsageNotStored(model=row.model))
            logger.error(
                "ALERT usage record not written (%s): request=%s model=%s status=%s "
                "input_tokens=%s output_tokens=%s cost_micro_usd=%d",
                type(error).__name__,
                row.request_id,
                row.model,
                row.status,
                row.input_tokens,
                row.output_tokens,
                row.cost_micro_usd,
                extra={
                    "alert": "usage_record_failed",
                    "request_id": row.request_id,
                    "model": row.model,
                    "status": row.status,
                    "input_tokens": row.input_tokens,
                    "output_tokens": row.output_tokens,
                    "cost_micro_usd": row.cost_micro_usd,
                },
            )
        return cost, estimated

    @staticmethod
    def _cost_of(attempt: _Attempt, status: AttemptStatus, chars: int) -> tuple[int, bool]:
        """Cost of an attempt in micro-USD, and whether it had to be estimated.

        A provider charges nothing for a call it refused (rate limit, server error,
        rejected request). A call that timed out or was cut off may be charged, and
        nobody reports its tokens: its cost is estimated from the length of the text.
        The same holds for a stream that failed after the provider had begun to answer,
        even if no text had arrived yet (thinking, the arguments of a tool call).
        """
        model, response = attempt.model, attempt.response
        if model.free:
            return 0, False
        if status in ("provider_error", "rejected") and not attempt.answering:
            return 0, False
        if (
            status == "ok"
            and response is not None
            and response.input_tokens is not None
            and response.output_tokens is not None
        ):
            return (
                cost_micro_usd(
                    model,
                    input_tokens=response.input_tokens,
                    output_tokens=response.output_tokens,
                ),
                False,
            )
        estimate = cost_micro_usd(
            model,
            input_tokens=estimate_tokens(chars),
            output_tokens=estimate_tokens(attempt.output_chars),
        )
        return estimate, True

    async def _stream_call(self, call: ModelCall, attempt: _Attempt) -> AsyncIterator[str]:
        """Yield the text pieces of one streamed call; leave the final response in ``attempt``.

        The time limit applies to the wait for each piece, the first one included.
        """
        source = self._client.stream(call)
        try:
            while True:
                try:
                    async with asyncio.timeout(call.timeout):
                        chunk = await anext(source)
                except StopAsyncIteration:
                    break
                attempt.answering = True
                if chunk.final is not None:
                    attempt.response = chunk.final
                elif chunk.text:
                    attempt.pieces.append(chunk.text)
                    yield chunk.text
            if attempt.response is None:
                raise ProviderError("incomplete", "the stream ended without its final message")
        finally:
            close = getattr(source, "aclose", None)
            if close is not None:
                await close()

    def _log_failure(self, kind: str, model: ModelConfig, attempt_no: int, request_id: str) -> None:
        # Never the text of a message: only which call failed and how.
        details = {"model": model.litellm_model, "error_kind": kind, "request_id": request_id}
        if kind in _ALERTS:
            # A fault of the deployment that no retry repairs. Users still get answers from
            # the other model, so somebody has to be told (GW-12).
            alert, what = _ALERTS[kind]
            logger.error(
                "ALERT %s: model=%s kind=%s attempt=%d request=%s",
                what,
                model.litellm_model,
                kind,
                attempt_no,
                request_id,
                extra={**details, "alert": alert},
            )
        else:
            logger.warning(
                "model call failed: model=%s kind=%s attempt=%d request=%s",
                model.litellm_model,
                kind,
                attempt_no,
                request_id,
                extra=details,
            )
