"""The analyst assistant: one question about one match, answered from tool results only.

The order of one question (UC-11):

1. Who asks: a coach or an analyst of the team, else ``Forbidden``.
2. The question is not longer than the limit, else ``InputTooLarge``.
3. The match is in the library of the team, else ``Forbidden``.
4. The team's share of the quota is held once for the whole question, else
   ``QuotaExceeded``. Nothing above this line calls a model.
5. Up to three model calls: the model asks for tools, the tools run for the match
   and team of the request, the model writes the answer.
6. The answer is checked: every number has to be a value of the tool results.

When Claude cannot answer, the question starts again from step 5 on the local
model, which calls the tools itself; nothing of the first conversation is sent
to it.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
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
from tacticlens_ai.assistant.schemas import CANNOT_ANSWER, AssistantAnswer, AssistantEvent
from tacticlens_ai.auth.base import AuthContext
from tacticlens_ai.gateway.errors import AllModelsFailed, GatewayError, InputTooLarge
from tacticlens_ai.gateway.gateway import Gateway
from tacticlens_ai.gateway.llm import ToolCall
from tacticlens_ai.gateway.schemas import Admission, LLMRequest, LLMResult
from tacticlens_ai.tools.base import MetricsProvider, MetricsUnavailable
from tacticlens_ai.tools.registry import TOOLS, ToolRun, run_tool, tool_definitions
from tacticlens_ai.tools.schemas import Stat, ToolOutput
from tacticlens_ai.usage.base import Purpose

logger = logging.getLogger("tacticlens_ai.assistant")

_TOOL_NAMES = frozenset(tool.name for tool in TOOLS)
# Numbers named in the request to write an answer again; more would not help the model.
_MAX_NAMED_NUMBERS = 20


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

    request_id: str | None = None
    model: str | None = None
    fallback_used: bool = False
    tools: list[str] = field(default_factory=list)
    model_calls: int = 0
    ungrounded_numbers: int = 0


def _model_name(result: LLMResult) -> str:
    """The provider's name of the model, without the provider: "claude-sonnet-5-6"."""
    return result.provider_model.split("/", 1)[-1]


def _correction(numbers: tuple[str, ...]) -> str:
    return (
        "Your answer was not shown to the user, because these numbers are not values in "
        f"the tool results: {', '.join(numbers[:_MAX_NAMED_NUMBERS])}. Write the answer "
        "again. Leave out every statement that needs one of these numbers, or say that "
        "the data for it are missing. Do not write such a number in another form either: "
        "not in words, not rounded, not as a symbol. The numbers you do write have to be "
        "values of the tool results, in digits, exactly as they are there."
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
        except ValueError:
            return False
        if not isinstance(arguments, dict):
            return False
    return True


class AssistantService:
    def __init__(
        self, *, gateway: Gateway, provider: MetricsProvider, config: AssistantConfig
    ) -> None:
        self._gateway = gateway
        self._provider = provider
        self._config = config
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

        Raises ``Forbidden``, ``InputTooLarge`` or ``QuotaExceeded`` before any model
        is called; ``MetricsUnavailable`` when the metrics provider fails;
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
    ) -> AsyncIterator[AssistantEvent]:
        """Like ``ask``, as a sequence of events that ends with the checked answer.

        A caller that stops reading has to close the generator (``aclose``), so that
        the held share of the quota is given back.
        """
        asked = _Question(
            text=question, match_id=match_id, team_id=team_id, ctx=ctx, purpose=purpose
        )
        trace = _Trace()
        try:
            async for event in self._answer(asked, model or self._config.model, trace):
                if event.answer is not None:
                    self._log(logging.INFO, event.answer.status, asked, trace)
                yield event
        except (AssistantError, GatewayError, MetricsUnavailable) as error:
            self._log(logging.WARNING, error.code, asked, trace)
            raise

    def _log(self, level: int, status: str, asked: _Question, trace: _Trace) -> None:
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
        try:
            async with asyncio.timeout(self._config.tool_timeout_seconds):
                allowed = await self._provider.check_access(
                    asked.match_id, asked.team_id, asked.ctx
                )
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
    ) -> AsyncIterator[AssistantEvent]:
        self._authorize(asked.team_id, asked.ctx)
        if not asked.text.strip():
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
            try:
                async for event in self._converse(asked, alias, admission, trace):
                    yield event
            except AllModelsFailed:
                fallback = self._gateway.fallback_for(alias, asked.purpose)
                if fallback is None:
                    raise
                # From the start: the local model gets the question, not the conversation
                # that the other model began, and calls the tools itself.
                trace.fallback_used = True
                trace.tools.clear()
                yield AssistantEvent(type="fallback")
                async for event in self._converse(asked, fallback, admission, trace):
                    yield event

    async def _converse(
        self, asked: _Question, alias: str, admission: Admission, trace: _Trace
    ) -> AsyncIterator[AssistantEvent]:
        """One conversation on one model: at most ``max_model_calls`` calls."""
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._config.system_prompt},
            {"role": "user", "content": asked.text},
        ]
        outputs: list[ToolOutput] = []  # of the tools that ran, in the order of the calls
        written_again = False
        result: LLMResult | None = None

        for call_no in range(1, self._config.max_model_calls + 1):
            last_call = call_no == self._config.max_model_calls
            result = await self._gateway.complete(
                LLMRequest(
                    team_id=asked.team_id,
                    user_id=asked.ctx.user_id,
                    purpose=asked.purpose,
                    model=alias,
                    messages=list(messages),
                    tools=tool_definitions(),
                    # Never another model in the middle of a conversation.
                    allow_fallback=False,
                ),
                admission=admission,
            )
            trace.model_calls += 1
            trace.model = _model_name(result)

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
                        if run.name not in trace.tools:
                            trace.tools.append(run.name)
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
                        used_tools=list(trace.tools),
                        model=trace.model,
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

        trace.tools.clear()
        yield AssistantEvent(
            type="answer",
            answer=AssistantAnswer(
                request_id=admission.request_id,
                answer=CANNOT_ANSWER,
                status="refused",
                used_stats=[],
                used_tools=[],
                model=trace.model or alias,
                fallback_used=trace.fallback_used,
            ),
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
