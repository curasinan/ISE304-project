"""The analyst assistant: one question about one match, answered from tool results only.

The order of one question (UC-11):

1. Who asks: a coach or an analyst of the team, else ``Forbidden``.
2. The question is not longer than the limit, else ``InputTooLarge``.
3. The match is in the library of the team, else ``Forbidden``.
4. The team's share of the quota is held once for the whole question, else
   ``QuotaExceeded``. Nothing above this line calls a model.
5. Up to three model calls: the model asks for tools, the tools run for the match
   and team of the request, the model writes the answer. A conversation that cannot
   end in an answer from tool results ends with a fixed reply.
6. The answer is checked: every number has to be a value of the tool results.

When Claude cannot answer, the question starts again from step 5 on the local
model, which calls the tools itself; nothing of the first conversation is sent
to it.
"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any

from tacticlens_ai.assistant.config import AssistantConfig
from tacticlens_ai.assistant.errors import (
    AssistantError,
    MatchNotInLibrary,
    NotAMember,
    RoleNotAllowed,
    UngroundedAnswer,
)
from tacticlens_ai.assistant.grounding import check_grounding, presentable
from tacticlens_ai.assistant.schemas import (
    CANNOT_ANSWER,
    AssistantAnswer,
    AssistantEvent,
    is_blank,
)
from tacticlens_ai.auth.base import AuthContext
from tacticlens_ai.gateway.errors import (
    AllModelsFailed,
    GatewayError,
    InputTooLarge,
    ProviderRejected,
)
from tacticlens_ai.gateway.gateway import Gateway
from tacticlens_ai.gateway.llm import ToolCall
from tacticlens_ai.gateway.schemas import Admission, LLMRequest, LLMResult
from tacticlens_ai.observability.events import (
    Observer,
    Observers,
    QuestionFinished,
    QuestionStarted,
)
from tacticlens_ai.tools.base import MetricsProvider, MetricsUnavailable
from tacticlens_ai.tools.registry import (
    TOOLS,
    ToolRun,
    cancel_requests,
    run_tool,
    tool_definitions,
)
from tacticlens_ai.tools.schemas import Stat, ToolOutput
from tacticlens_ai.usage.base import Purpose

logger = logging.getLogger("tacticlens_ai.assistant")

_TOOL_NAMES = frozenset(tool.name for tool in TOOLS)
# Numbers named in the request to write an answer again; more would not help the model.
_MAX_NAMED_NUMBERS = 20
_MAX_NAMED_LENGTH = 40  # of each of them


@dataclass(frozen=True)
class _Question:
    text: str
    match_id: str
    team_id: str
    ctx: AuthContext
    purpose: Purpose


@dataclass
class _Trace:
    """What the log record of a question says. Never the question, an answer or tool data."""

    started: float = field(default_factory=time.monotonic)
    request_id: str | None = None
    model: str | None = None  # the model that was called last
    fallback_used: bool = False
    tools: list[str] = field(default_factory=list)  # every tool that ran, for any answer
    model_calls: int = 0  # calls that were made, answered or not
    ungrounded_numbers: int = 0


def _correction(numbers: tuple[str, ...]) -> str:
    named = ", ".join(number[:_MAX_NAMED_LENGTH] for number in numbers[:_MAX_NAMED_NUMBERS])
    return (
        "Your answer was not shown to the user, because these numbers are not values in "
        f"the tool results: {named}. Write the answer "
        "again. Leave out every statement that needs one of these numbers, or say that "
        "the data for it are missing. Do not write such a number at all, not even to say "
        "that it is wrong or not in the data, and not in another form: not in words, not "
        "rounded, not as a symbol. The numbers you do write have to be values of the tool "
        "results, in digits, exactly as they are there."
    )


def _sendable(calls: tuple[ToolCall, ...]) -> bool:
    """Can a message with these tool calls be sent back to the provider?

    The arguments of every call have to be one JSON object. A message with anything
    else (text that was cut off, a list) is refused when the next request is built, and
    the whole question would end as a rejected request.
    """
    for call in calls:
        try:
            arguments = json.loads(call.arguments)
        except (ValueError, RecursionError):  # RecursionError: thousands of nested brackets
            return False
        if not isinstance(arguments, dict):
            return False
    return True


class AssistantService:
    def __init__(
        self,
        *,
        gateway: Gateway,
        provider: MetricsProvider,
        config: AssistantConfig,
        observers: Sequence[Observer] = (),
    ) -> None:
        self._gateway = gateway
        self._provider = provider
        self._config = config
        self._observers = Observers(observers)
        # A model name the gateway does not know is refused when the service starts,
        # not at the first question.
        gateway.fallback_for(config.model, "assistant")

    @property
    def config(self) -> AssistantConfig:
        return self._config

    async def ask(
        self,
        *,
        question: str,
        match_id: str,
        team_id: str,
        ctx: AuthContext,
        purpose: Purpose = "assistant",
        model: str | None = None,
    ) -> AssistantAnswer:
        """Answer one question, or raise the reason why there is no answer.

        Raises ``Forbidden``, ``InputTooLarge`` (the question is too long) or
        ``QuotaExceeded`` before any model is called; ``MetricsUnavailable`` when the
        metrics provider fails;
        ``UngroundedAnswer`` when the model does not write an answer whose numbers
        come from the tool results; ``ProviderRejected`` or ``AllModelsFailed`` when
        no model produced an answer.
        """
        answer: AssistantAnswer | None = None
        async for event in self.events(
            question=question,
            match_id=match_id,
            team_id=team_id,
            ctx=ctx,
            purpose=purpose,
            model=model,
        ):
            answer = event.answer or answer
        if answer is None:  # pragma: no cover - events() ends with an answer or an exception
            raise RuntimeError("the assistant ended without an answer")
        return answer

    async def events(
        self,
        *,
        question: str,
        match_id: str,
        team_id: str,
        ctx: AuthContext,
        purpose: Purpose = "assistant",
        model: str | None = None,
    ) -> AsyncGenerator[AssistantEvent]:
        """Like ``ask``, as a sequence of events that ends with the checked answer.

        A caller that stops reading has to close the generator (``aclose``), so that
        the held share of the quota is given back.
        """
        asked = _Question(
            text=question, match_id=match_id, team_id=team_id, ctx=ctx, purpose=purpose
        )
        trace = _Trace()
        answered = False
        try:
            # Closed at once when the caller stops reading, not when Python collects them.
            async with aclosing(self._answer(asked, model or self._config.model, trace)) as steps:
                async for event in steps:
                    if event.answer is not None:
                        answered = True
                        self._report(
                            logging.INFO, event.answer.status, asked, trace, event.answer.answer
                        )
                    yield event
        except (AssistantError, GatewayError, MetricsUnavailable) as error:
            self._report(logging.WARNING, error.code, asked, trace)
            raise
        except (asyncio.CancelledError, GeneratorExit):
            if not answered:  # calls that were made may have been paid
                self._report(logging.WARNING, "cancelled", asked, trace)
            raise
        except Exception:
            self._report(logging.ERROR, "internal_error", asked, trace)
            raise

    def _report(
        self,
        level: int,
        status: str,
        asked: _Question,
        trace: _Trace,
        answer: str | None = None,
    ) -> None:
        """Write the outcome of a question to the log and tell the monitoring."""
        self._observers.question_finished(
            QuestionFinished(
                request_id=trace.request_id,
                purpose=asked.purpose,
                status=status,
                seconds=time.monotonic() - trace.started,
                model=trace.model,
                model_calls=trace.model_calls,
                fallback_used=trace.fallback_used,
                tools=tuple(trace.tools),
                ungrounded_numbers=trace.ungrounded_numbers,
                answer=answer,
            )
        )
        logger.log(
            level,
            "assistant question %s: request=%s model=%s model_calls=%d",
            status,
            trace.request_id,
            trace.model,
            trace.model_calls,
            extra={
                "request_id": trace.request_id,
                "team_id": asked.team_id,
                "user_id": asked.ctx.user_id,
                "match_id": asked.match_id,
                "status": status,
                "model": trace.model,
                "fallback_used": trace.fallback_used,
                "tools": list(trace.tools),
                "model_calls": trace.model_calls,
                "ungrounded_numbers": trace.ungrounded_numbers,
                "prompt_version": self._config.prompt_version,
            },
        )

    # --- before any model call ----------------------------------------------------

    def _authorize(self, team_id: str, ctx: AuthContext) -> None:
        roles = [m.role for m in ctx.memberships if m.team_id == team_id]
        if not roles:
            raise NotAMember
        if not any(role in self._config.allowed_roles for role in roles):
            raise RoleNotAllowed

    async def _may_read(self, asked: _Question) -> bool:
        requests = cancel_requests()
        try:
            async with asyncio.timeout(self._config.tool_timeout_seconds):
                allowed = await self._provider.check_access(
                    asked.match_id, asked.team_id, asked.ctx
                )
        except asyncio.CancelledError:
            if cancel_requests() > requests:
                raise
            logger.error("metrics provider cancelled its own work in check_access")
            raise MetricsUnavailable("check_access") from None
        except Exception as error:
            # A provider that fails is not a provider that says no.
            logger.error("metrics provider failed in check_access (%s)", type(error).__name__)
            raise MetricsUnavailable("check_access") from None
        if not isinstance(allowed, bool):
            logger.error("metrics provider returned no true or false in check_access")
            raise MetricsUnavailable("check_access")
        return allowed

    # --- the question ---------------------------------------------------------------

    async def _answer(
        self, asked: _Question, alias: str, trace: _Trace
    ) -> AsyncGenerator[AssistantEvent]:
        self._authorize(asked.team_id, asked.ctx)
        if is_blank(asked.text):
            raise ValueError("the question is empty")
        if len(asked.text) > self._config.max_question_chars:
            raise InputTooLarge(
                limit_chars=self._config.max_question_chars, actual_chars=len(asked.text)
            )
        if not await self._may_read(asked):
            raise MatchNotInLibrary

        async with self._gateway.admission(
            team_id=asked.team_id, purpose=asked.purpose, model=alias
        ) as admission:
            trace.request_id = admission.request_id
            self._observers.question_started(
                QuestionStarted(
                    request_id=admission.request_id,
                    purpose=asked.purpose,
                    question=asked.text,
                    prompt=self._config.prompt,
                )
            )
            try:
                async with aclosing(self._converse(asked, alias, admission, trace)) as steps:
                    async for event in steps:
                        yield event
                return
            except AllModelsFailed as failed:
                fallback = self._gateway.fallback_for(alias, asked.purpose)
                if fallback is None:
                    raise
                first_failures = failed.failures
            # From the start: the local model gets the question, not the conversation
            # that the other model began, and calls the tools itself.
            trace.fallback_used = True
            yield AssistantEvent(type="fallback")
            try:
                async with aclosing(self._converse(asked, fallback, admission, trace)) as steps:
                    async for event in steps:
                        yield event
            except AllModelsFailed as failed:
                raise AllModelsFailed(first_failures + failed.failures) from None
            except ProviderRejected as rejected:
                # As in the gateway: a fallback model that refuses the request is one more
                # failed model. The cause is the first failure, and trying again can help.
                failures = (*first_failures, (rejected.model, "bad_request"))
                raise AllModelsFailed(failures) from None

    async def _converse(
        self, asked: _Question, alias: str, admission: Admission, trace: _Trace
    ) -> AsyncGenerator[AssistantEvent]:
        """One conversation on one model: at most ``max_model_calls`` calls."""
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._config.system_prompt},
            {"role": "user", "content": asked.text},
        ]
        outputs: list[ToolOutput] = []  # of the tools that ran, in the order of the calls
        used_tools: list[str] = []
        written_again = False
        # Without the provider: "claude-sonnet-5-6".
        model = self._gateway.provider_model(alias).split("/", 1)[-1]

        for call_no in range(1, self._config.max_model_calls + 1):
            last_call = call_no == self._config.max_model_calls
            if last_call and not outputs:
                break  # no tool would run any more, and nothing else can be shown
            trace.model = model
            trace.model_calls += 1
            try:
                result = await self._complete(asked, alias, messages, admission)
            except InputTooLarge:
                trace.model_calls -= 1  # refused by the gateway before the call
                if call_no == 1:
                    raise
                # The tool results made it too long; the user has nothing to shorten.
                logger.warning(
                    "the conversation is too long to go on: request=%s", admission.request_id
                )
                break

            if result.tool_calls and result.finish_reason == "tool_calls":
                if last_call or not _sendable(result.tool_calls):
                    break  # nobody would read the results, or they could not be sent
                messages.append(result.message)
                for run in await self._run_tools(result.tool_calls, asked):
                    messages.append(
                        {"role": "tool", "tool_call_id": run.call_id, "content": run.content}
                    )
                    if run.output is not None:
                        outputs.append(run.output)
                        for names in (used_tools, trace.tools):
                            if run.name not in names:
                                names.append(run.name)
                    yield AssistantEvent(
                        type="tool",
                        tool=run.name if run.name in _TOOL_NAMES else "unknown",
                        found=run.output is not None and run.output.found,
                    )
                continue

            text = presentable(result.text)
            if result.finish_reason != "stop" or not text or not outputs:
                # Cut off, blocked, empty, or written without any tool result.
                break
            check = check_grounding(text, outputs)
            if check.grounded:
                found = [stat for output in outputs if output.found for stat in output.stats]
                yield AssistantEvent(
                    type="answer",
                    answer=AssistantAnswer(
                        request_id=admission.request_id,
                        answer=text,
                        status="answered" if found else "no_data",
                        used_stats=list(check.cited) or _each_once(found),
                        used_tools=used_tools,
                        model=model,
                        fallback_used=trace.fallback_used,
                    ),
                )
                return
            trace.ungrounded_numbers = len(check.ungrounded)
            if written_again or last_call:
                raise UngroundedAnswer(len(check.ungrounded))
            written_again = True
            messages.append(result.message)
            messages.append({"role": "user", "content": _correction(check.ungrounded)})

        yield AssistantEvent(
            type="answer",
            answer=AssistantAnswer(
                request_id=admission.request_id,
                answer=CANNOT_ANSWER,
                status="refused",
                used_stats=[],
                used_tools=[],
                model=model,
                fallback_used=trace.fallback_used,
            ),
        )

    async def _complete(
        self,
        asked: _Question,
        alias: str,
        messages: list[dict[str, Any]],
        admission: Admission,
    ) -> LLMResult:
        return await self._gateway.complete(
            LLMRequest(
                team_id=asked.team_id,
                user_id=asked.ctx.user_id,
                purpose=asked.purpose,
                model=alias,
                messages=list(messages),
                tools=tool_definitions(),
                # Never another model in the middle of a conversation.
                allow_fallback=False,
                prompt=self._config.prompt,
            ),
            admission=admission,
        )

    async def _run_tools(self, calls: tuple[ToolCall, ...], asked: _Question) -> list[ToolRun]:
        """Run the tool calls of one step at the same time; keep their order."""
        limit = self._config.max_tool_calls_per_step
        tasks: list[asyncio.Task[ToolRun]] = []
        try:
            async with asyncio.timeout(self._config.tool_timeout_seconds):
                try:
                    async with asyncio.TaskGroup() as group:
                        tasks = [
                            group.create_task(
                                run_tool(
                                    self._provider,
                                    call,
                                    match_id=asked.match_id,
                                    team_id=asked.team_id,
                                    ctx=asked.ctx,
                                )
                            )
                            for call in calls[:limit]
                        ]
                except ExceptionGroup as failed:
                    # One tool failed; the group has stopped the others.
                    raise failed.exceptions[0] from None
        except TimeoutError:
            logger.error("metrics provider did not answer in time")
            raise MetricsUnavailable("the tools of one step") from None
        runs = [task.result() for task in tasks]
        runs += [
            ToolRun(
                call_id=call.id,
                name=call.name,
                error=f"Too many tool calls in one step: at most {limit} are run.",
            )
            for call in calls[limit:]
        ]
        return runs


def _each_once(stats: list[Stat]) -> list[Stat]:
    once: list[Stat] = []
    for stat in stats:
        if stat not in once:
            once.append(stat)
    return once
